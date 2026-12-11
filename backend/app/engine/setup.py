"""Setup: generate the test table DDL, split an (edited) script into statements, and run it on EF, HD or both.

The generated script never contains a password: a separate owner is created as a schema-only account
(CREATE USER ... NO AUTHENTICATION, 18c+), which nobody logs in to; the connected user creates the objects.
"""
from __future__ import annotations

import logging
import re
import threading
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..db import Database
from ..oracle.source import TARGETS, SourceError, Target
from .events import EventHub
from .runner import error_text
from .targets import TargetRegistry

log = logging.getLogger("exacompare.setup")

_IDENT = r"^[A-Za-z][A-Za-z0-9_$#]{0,29}$"

COMPRESSION = {
    "none": "NOCOMPRESS",
    "oltp": "ROW STORE COMPRESS ADVANCED",
    "query_low": "COLUMN STORE COMPRESS FOR QUERY LOW",
    "query_high": "COLUMN STORE COMPRESS FOR QUERY HIGH",
    "archive_low": "COLUMN STORE COMPRESS FOR ARCHIVE LOW",
    "archive_high": "COLUMN STORE COMPRESS FOR ARCHIVE HIGH",
}


class SetupOptions(BaseModel):
    owner: str = Field(default="EXACMP", pattern=_IDENT)
    create_owner: bool = False             # schema-only account (no password); needs CREATE USER
    drop_existing: bool = True
    tablespace: str = Field(default="USERS", pattern=_IDENT)
    table: str = Field(default="T_EXACMP", pattern=_IDENT)
    rows: int = Field(default=10_000_000, ge=1_000, le=5_000_000_000)
    row_size: int = Field(default=200, ge=10, le=4000)    # PAD column length, bytes
    compression: Literal["none", "oltp", "query_low", "query_high", "archive_low", "archive_high"] = "none"
    cell_flash_cache: Literal["DEFAULT", "KEEP", "NONE"] = "DEFAULT"
    parallel: int = Field(default=8, ge=1, le=256)
    index_c1: bool = True                 # selective index for single-block (OLTP-style) tests
    gather_stats: bool = True


def generate_ddl(o: SetupOptions) -> str:
    owner, t = o.owner.upper(), f"{o.owner.upper()}.{o.table.upper()}"
    ts = o.tablespace.upper()
    # 100,000 distinct C1 values: an index lookup on C1 returns rows/100,000 rows, read block by block
    keys = 100_000
    gen = min(100_000, max(1_000, int(o.rows ** 0.5) + 1))
    lines = [
        f"-- ExaCompare test table: {o.rows:,} rows, PAD {o.row_size} bytes, {COMPRESSION[o.compression]},",
        f"-- CELL_FLASH_CACHE {o.cell_flash_cache}, loaded with parallel degree {o.parallel}.",
        "-- Run the same script on EF and HD so both sides hold the same data. Edit freely.",
        "",
    ]
    if o.create_owner:
        lines += [
            "-- Schema-only owner: no password, nobody logs in as it (Oracle 18c+).",
            "BEGIN",
            f"  EXECUTE IMMEDIATE 'CREATE USER {owner} NO AUTHENTICATION DEFAULT TABLESPACE {ts} "
            f"QUOTA UNLIMITED ON {ts}';",
            "EXCEPTION WHEN OTHERS THEN IF SQLCODE != -1920 THEN RAISE; END IF;   -- ORA-01920: already exists",
            "END;",
            "/",
            "",
        ]
    if o.drop_existing:
        lines += [
            "BEGIN",
            f"  EXECUTE IMMEDIATE 'DROP TABLE {t} PURGE';",
            "EXCEPTION WHEN OTHERS THEN IF SQLCODE != -942 THEN RAISE; END IF;    -- ORA-00942: does not exist",
            "END;",
            "/",
            "",
        ]
    lines += [
        f"CREATE TABLE {t} (",
        "  id   NUMBER       NOT NULL,",
        "  c1   NUMBER       NOT NULL,",
        "  c2   NUMBER       NOT NULL,",
        "  d1   DATE         NOT NULL,",
        f"  pad  VARCHAR2({o.row_size}) NOT NULL",
        f") TABLESPACE {ts}",
        f"  {COMPRESSION[o.compression]}",
        f"  STORAGE (CELL_FLASH_CACHE {o.cell_flash_cache})",
        "  NOLOGGING;",
        "",
        "ALTER SESSION ENABLE PARALLEL DML;",
        "",
        "-- Direct-path load (needed for HCC). PAD holds one letter repeated, so PAD LIKE '%X%' keeps ~1 row in 26.",
        f"INSERT /*+ APPEND PARALLEL({o.parallel}) */ INTO {t} (id, c1, c2, d1, pad)",
        "SELECT id,",
        f"       MOD(id, {keys}),",
        "       MOD(id * 7919, 1000),",
        "       DATE '2020-01-01' + MOD(id, 1826),",
        f"       RPAD(TO_CHAR(id), {o.row_size}, CHR(65 + MOD(id, 26)))",
        "  FROM (SELECT ROWNUM AS id",
        f"          FROM (SELECT LEVEL FROM dual CONNECT BY LEVEL <= {gen}) a,",
        f"               (SELECT LEVEL FROM dual CONNECT BY LEVEL <= {gen}) b",
        f"         WHERE ROWNUM <= {o.rows});",
        "",
        "COMMIT;",
        "",
        f"ALTER TABLE {t} NOLOGGING NOPARALLEL;",
        "",
    ]
    if o.index_c1:
        lines += [
            f"CREATE INDEX {owner}.{o.table.upper()}_IX1 ON {t} (c1) TABLESPACE {ts} PARALLEL {o.parallel} NOLOGGING;",
            f"ALTER INDEX {owner}.{o.table.upper()}_IX1 NOPARALLEL;",
            "",
        ]
    if o.gather_stats:
        lines += [
            "BEGIN",
            f"  DBMS_STATS.GATHER_TABLE_STATS(ownname => '{owner}', tabname => '{o.table.upper()}',",
            f"                                degree => {o.parallel}, cascade => TRUE);",
            "END;",
            "/",
            "",
        ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------------
# Script splitting: ';' ends a SQL statement at the end of a line; PL/SQL blocks end with a '/' line.
# ---------------------------------------------------------------------------------------------------
_PLSQL_START = re.compile(
    r"^\s*(BEGIN|DECLARE|CREATE\s+(OR\s+REPLACE\s+)?(EDITIONABLE\s+|NONEDITIONABLE\s+)?"
    r"(PROCEDURE|FUNCTION|PACKAGE|TRIGGER|TYPE|LIBRARY))\b", re.I)


def _strip_comment_lines(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.strip().startswith("--")).strip()


def _ends_with_semicolon(line: str) -> bool:
    """';' at the end of the line, outside quotes and not inside a trailing -- comment."""
    in_q = False
    last = ""
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == "'":
            in_q = not in_q
        elif not in_q and line.startswith("--", i):
            break
        if not ch.isspace():
            last = ch if not in_q else ""
        i += 1
    return last == ";" and not in_q


def split_script(script: str) -> list[str]:
    stmts: list[str] = []
    buf: list[str] = []
    plsql = False
    for line in script.splitlines():
        stripped = line.strip()
        if not buf and (not stripped or stripped.startswith("--")):
            continue
        if not buf:
            plsql = bool(_PLSQL_START.match(line))
        if plsql:
            if stripped == "/":
                text = _strip_comment_lines("\n".join(buf))
                if text:
                    stmts.append(text)
                buf = []
            else:
                buf.append(line)
            continue
        if stripped == "/":            # SQL*Plus: '/' runs the buffer (or re-runs the last statement: ignore)
            text = _strip_comment_lines("\n".join(buf)).rstrip().rstrip(";").rstrip()
            if text:
                stmts.append(text)
            buf = []
            continue
        buf.append(line)
        if _ends_with_semicolon(line):
            text = _strip_comment_lines("\n".join(buf)).rstrip()
            text = re.sub(r";\s*(--.*)?$", "", text).rstrip()
            if text:
                stmts.append(text)
            buf = []
    tail = _strip_comment_lines("\n".join(buf))
    if tail:
        stmts.append(tail.rstrip().rstrip(";").rstrip())
    return stmts


def first_line(stmt: str, width: int = 90) -> str:
    s = " ".join(stmt.split())
    return s if len(s) <= width else s[: width - 1] + "…"


# ---------------------------------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------------------------------
class SetupRequest(BaseModel):
    targets: Literal["ef", "hd", "both"] = "both"
    ddl: str = Field(min_length=1, max_length=200_000)
    owner: str = Field(default="EXACMP", pattern=_IDENT)
    table: str = Field(default="T_EXACMP", pattern=_IDENT)
    options: dict[str, Any] = {}


class SetupManager:
    def __init__(self, db: Database, targets: TargetRegistry, hub: EventHub, busy: callable = lambda: None):
        self.db, self.targets, self.hub = db, targets, hub
        self._busy = busy                 # returns a reason when a run is active
        self._lock = threading.Lock()
        self._active: int | None = None
        self._cancel = threading.Event()
        self._threads: list[threading.Thread] = []

    @property
    def active(self) -> int | None:
        return self._active

    def start(self, req: SetupRequest) -> int:
        sides: list[Target] = list(TARGETS) if req.targets == "both" else [req.targets]  # type: ignore[list-item]
        missing = [t.upper() for t in sides if self.targets.get(t) is None]
        if missing:
            raise SourceError(f"connect {' and '.join(missing)} first")
        stmts = split_script(req.ddl)
        if not stmts:
            raise SourceError("the script has no statements")
        with self._lock:
            if self._active is not None:
                raise RuntimeError(f"setup job {self._active} is still running")
            if reason := self._busy():
                raise RuntimeError(reason)
            job_id = self.db.create_job(req.targets, req.options | {"owner": req.owner, "table": req.table}, req.ddl)
            self._active = job_id
            self._cancel.clear()
        owner = f"job:{job_id}"
        self.hub.open(owner)
        self.hub.publish(owner, {"type": "job_started", "job_id": job_id, "targets": sides,
                                 "statements": [first_line(s) for s in stmts]})
        results: dict[str, Any] = {}
        self._threads = [threading.Thread(target=self._side, args=(job_id, t, stmts, req, results),
                                          name=f"setup-{job_id}-{t}", daemon=True) for t in sides]
        for th in self._threads:
            th.start()
        threading.Thread(target=self._finish, args=(job_id, results), daemon=True).start()
        return job_id

    def cancel(self, job_id: int) -> bool:
        if self._active != job_id:
            return False
        self._cancel.set()
        for t in TARGETS:
            src = self.targets.get(t)
            if src is not None:
                src.cancel()
        return True

    def wait(self, timeout: float | None = None) -> None:
        for th in list(self._threads):
            th.join(timeout)

    def _side(self, job_id: int, target: Target, stmts: list[str], req: SetupRequest, results: dict) -> None:
        owner = f"job:{job_id}"
        src = self.targets.get(target)
        res: dict[str, Any] = {"status": "running", "done": 0, "error": None, "segments": None}
        results[target] = res

        def on_statement(i: int, phase: str, elapsed_ms: float | None = None, rowcount: int | None = None) -> bool:
            self.hub.publish(owner, {"type": "statement", "target": target, "index": i, "phase": phase,
                                     "elapsed_ms": elapsed_ms, "rowcount": rowcount})
            if phase == "done":
                res["done"] = i + 1
            return not self._cancel.is_set()

        try:
            src.run_script(stmts, on_statement)
            res["status"] = "cancelled" if self._cancel.is_set() else "ok"
        except Exception as exc:  # noqa: BLE001
            res["status"] = "cancelled" if self._cancel.is_set() else "failed"
            res["error"] = error_text(exc)
            self.hub.publish(owner, {"type": "statement", "target": target, "index": res["done"], "phase": "failed",
                                     "error": res["error"]})
        try:
            res["segments"] = src.segment_info(req.owner.upper(), req.table.upper()).model_dump()
        except Exception as exc:  # noqa: BLE001
            res["segments_error"] = error_text(exc)
        self.hub.publish(owner, {"type": "side_finished", "target": target, **res})

    def _finish(self, job_id: int, results: dict) -> None:
        for th in self._threads:
            th.join()
        states = {r["status"] for r in results.values()}
        status = "failed" if "failed" in states else "cancelled" if "cancelled" in states else "ok"
        self.db.finish_job(job_id, status, results)
        with self._lock:
            self._active = None
        self.hub.publish(f"job:{job_id}", {"type": "job_finished", "job_id": job_id, "status": status,
                                           "results": results})
        log.info("setup job %s %s", job_id, status)
