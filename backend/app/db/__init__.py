"""SQLite access through stdlib sqlite3 in WAL mode. Hand-written schema, numbered migrations, no ORM."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2
SCHEMA_FILE = Path(__file__).with_name("schema.sql")

# Columns a saved connection may carry. There is deliberately no password among them.
SAVED_FIELDS = ("target", "label", "dsn", "username", "sysdba", "config_dir", "wallet_location")


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        memory = str(path) == ":memory:"
        if not memory:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._lock = threading.RLock()
        self._memory = memory
        self._local = threading.local()
        self._all: list[sqlite3.Connection] = []
        self._shared = self._open() if memory else None
        if not memory:
            self.conn.execute("PRAGMA journal_mode = WAL")
            os.chmod(self.path, 0o600)
        self.migrate()

    def _open(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(self.path) if not self._memory else ":memory:", check_same_thread=False,
                            isolation_level=None, timeout=15)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        with self._lock:
            self._all.append(c)
        return c

    @property
    def conn(self) -> sqlite3.Connection:
        """One connection per thread (WAL: readers never block the run thread's writes)."""
        if self._shared is not None:
            return self._shared
        c = getattr(self._local, "conn", None)
        if c is None:
            c = self._local.conn = self._open()
        return c

    # ---- schema ---------------------------------------------------------------------------
    def migrate(self) -> None:
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError(f"Database {self.path} has schema {version}, newer than this program "
                               f"({SCHEMA_VERSION}). Upgrade ExaCompare.")
        if version < SCHEMA_VERSION:
            self.conn.executescript(SCHEMA_FILE.read_text())
            for step in range(version + 1, SCHEMA_VERSION + 1):
                getattr(self, f"_migrate_v{step}", lambda: None)()
            self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def columns(self, table: str) -> set[str]:
        return {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}

    def tables(self) -> list[str]:
        return [r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]

    def close(self) -> None:
        with self._lock:
            for c in self._all:
                try:
                    c.close()
                except sqlite3.Error:
                    pass
            self._all.clear()
        self._local = threading.local()

    # ---- saved connections ----------------------------------------------------------------
    def save_connection(self, **kw: Any) -> int:
        unknown = set(kw) - set(SAVED_FIELDS)
        if unknown:   # a password (or anything else) must never reach this table
            raise ValueError(f"not a saved-connection field: {sorted(unknown)}")
        row = {k: kw.get(k) for k in SAVED_FIELDS}
        row["sysdba"] = 1 if row["sysdba"] else 0
        with self._lock:
            self.conn.execute(
                "INSERT INTO saved_connections(target, label, dsn, username, sysdba, config_dir, wallet_location,"
                " last_used) VALUES (:target, :label, :dsn, :username, :sysdba, :config_dir, :wallet_location, :now)"
                " ON CONFLICT(target, dsn, username, sysdba) DO UPDATE SET last_used = :now,"
                " label = COALESCE(:label, label), config_dir = :config_dir, wallet_location = :wallet_location",
                {**row, "now": utcnow()})
            return self.conn.execute(
                "SELECT id FROM saved_connections WHERE target = ? AND dsn = ? AND username = ? AND sysdba = ?",
                (row["target"], row["dsn"], row["username"], row["sysdba"])).fetchone()[0]

    def list_connections(self, target: str | None = None, limit: int = 8) -> list[dict[str, Any]]:
        sql = "SELECT * FROM saved_connections"
        args: tuple = ()
        if target:
            sql += " WHERE target = ?"
            args = (target,)
        rows = self.conn.execute(sql + " ORDER BY last_used DESC, id DESC LIMIT ?", (*args, limit)).fetchall()
        return [{**dict(r), "sysdba": bool(r["sysdba"])} for r in rows]

    def delete_connection(self, cid: int) -> bool:
        with self._lock:
            return self.conn.execute("DELETE FROM saved_connections WHERE id = ?", (cid,)).rowcount > 0

    # ---- queries and runs -----------------------------------------------------------------
    def query_id(self, sql_hash: str, sql_text: str) -> int:
        with self._lock:
            self.conn.execute("INSERT INTO queries(sql_hash, sql_text, first_seen) VALUES (?, ?, ?)"
                              " ON CONFLICT(sql_hash) DO NOTHING", (sql_hash, sql_text, utcnow()))
            return self.conn.execute("SELECT id FROM queries WHERE sql_hash = ?", (sql_hash,)).fetchone()[0]

    def create_run(self, query_id: int, params: dict, targets: dict, label: str | None, demo: bool) -> int:
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO runs(query_id, created_at, status, label, demo, params_json, targets_json)"
                " VALUES (?, ?, 'running', ?, ?, ?, ?)",
                (query_id, utcnow(), label, 1 if demo else 0, json.dumps(params), json.dumps(targets)))
            return cur.lastrowid

    def finish_run(self, run_id: int, status: str, error: str | None = None) -> None:
        with self._lock:
            self.conn.execute("UPDATE runs SET status = ?, error = ?, finished_at = ? WHERE id = ?",
                              (status, error, utcnow(), run_id))

    def interrupt_running(self) -> int:
        """Runs left 'running' by a previous process (crash, kill) become 'interrupted'."""
        with self._lock:
            n = self.conn.execute("UPDATE runs SET status = 'interrupted', finished_at = ? WHERE status = 'running'",
                                  (utcnow(),)).rowcount
            self.conn.execute("UPDATE iterations SET status = 'failed', error = 'interrupted' WHERE status = 'running'")
            return n

    @staticmethod
    def _run(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        d = dict(row)
        d["params"] = json.loads(d.pop("params_json"))
        d["targets"] = json.loads(d.pop("targets_json"))
        d["demo"] = bool(d["demo"])
        return d

    def get_run(self, run_id: int) -> dict[str, Any] | None:
        return self._run(self.conn.execute(
            "SELECT r.*, q.sql_text, q.sql_hash FROM runs r JOIN queries q ON q.id = r.query_id WHERE r.id = ?",
            (run_id,)).fetchone())

    def list_runs(self, limit: int = 200, *, q: str | None = None, status: str | None = None,
                  query_id: int | None = None, since: str | None = None, until: str | None = None,
                  demo: bool | None = None) -> list[dict[str, Any]]:
        """Newest first. q matches the SQL text, the label or the query name (case-insensitive substring);
        since/until compare with created_at (ISO dates or timestamps, UTC)."""
        where, args = [], []
        if q:
            where.append("(instr(lower(q.sql_text), ?) > 0 OR instr(lower(coalesce(r.label, '')), ?) > 0"
                         " OR instr(lower(coalesce(q.name, '')), ?) > 0)")
            args += [q.lower()] * 3
        if status:
            where.append("r.status = ?"); args.append(status)
        if query_id is not None:
            where.append("r.query_id = ?"); args.append(query_id)
        if since:
            where.append("r.created_at >= ?"); args.append(since)
        if until:
            # a bare date means the whole day
            where.append("r.created_at < ?"); args.append(until + "T99" if len(until) == 10 else until)
        if demo is not None:
            where.append("r.demo = ?"); args.append(1 if demo else 0)
        rows = self.conn.execute(
            "SELECT r.*, q.sql_text, q.sql_hash, q.name AS query_name FROM runs r JOIN queries q ON q.id = r.query_id"
            + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY r.id DESC LIMIT ?",
            (*args, limit)).fetchall()
        return [self._run(r) for r in rows]

    def measured_elapsed(self, run_ids: list[int]) -> dict[int, dict[str, list[float]]]:
        """run id -> side -> elapsed_ms of its measured iterations (ok, not warm-up), in order."""
        out: dict[int, dict[str, list[float]]] = {}
        for chunk in range(0, len(run_ids), 500):
            ids = run_ids[chunk:chunk + 500]
            for r in self.conn.execute(
                    f"SELECT run_id, target, elapsed_ms FROM iterations WHERE run_id IN ({','.join('?' * len(ids))})"
                    " AND status = 'ok' AND warmup = 0 AND elapsed_ms IS NOT NULL ORDER BY run_id, seq", ids):
                out.setdefault(r[0], {}).setdefault(r[1], []).append(r[2])
        return out

    def plan_hashes(self, run_ids: list[int]) -> dict[int, dict[str, list[int]]]:
        out: dict[int, dict[str, list[int]]] = {}
        for chunk in range(0, len(run_ids), 500):
            ids = run_ids[chunk:chunk + 500]
            for r in self.conn.execute(
                    f"SELECT DISTINCT run_id, target, plan_hash_value FROM iterations WHERE run_id IN"
                    f" ({','.join('?' * len(ids))}) AND plan_hash_value IS NOT NULL AND warmup = 0"
                    " ORDER BY run_id, target, plan_hash_value", ids):
                out.setdefault(r[0], {}).setdefault(r[1], []).append(r[2])
        return out

    # ---- queries (for the trend) ------------------------------------------------------------
    def list_queries(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT q.id, q.sql_hash, q.sql_text, q.name, q.first_seen, count(r.id) AS runs,"
            " max(r.created_at) AS last_run FROM queries q JOIN runs r ON r.query_id = q.id"
            " GROUP BY q.id ORDER BY last_run DESC")]

    def get_query(self, query_id: int) -> dict[str, Any] | None:
        r = self.conn.execute("SELECT * FROM queries WHERE id = ?", (query_id,)).fetchone()
        return dict(r) if r else None

    def name_query(self, query_id: int, name: str | None) -> bool:
        with self._lock:
            return self.conn.execute("UPDATE queries SET name = ? WHERE id = ?",
                                     (name or None, query_id)).rowcount > 0

    # ---- logins (network access) ------------------------------------------------------------
    def set_login(self, username: str, pw_hash: str) -> bool:
        """Create or update; True when it was new."""
        with self._lock:
            new = self.login_hash(username) is None
            self.conn.execute("INSERT INTO logins(username, pw_hash, updated_at) VALUES (?, ?, ?)"
                              " ON CONFLICT(username) DO UPDATE SET pw_hash = excluded.pw_hash,"
                              " updated_at = excluded.updated_at", (username, pw_hash, utcnow()))
            return new

    def login_hash(self, username: str) -> str | None:
        r = self.conn.execute("SELECT pw_hash FROM logins WHERE username = ?", (username,)).fetchone()
        return r[0] if r else None

    def list_logins(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute("SELECT username, updated_at FROM logins ORDER BY username")]

    def delete_login(self, username: str) -> bool:
        with self._lock:
            return self.conn.execute("DELETE FROM logins WHERE username = ?", (username,)).rowcount > 0

    def delete_run(self, run_id: int) -> bool:
        with self._lock:
            self.conn.execute("DELETE FROM job_events WHERE owner = ?", (f"run:{run_id}",))
            return self.conn.execute("DELETE FROM runs WHERE id = ?", (run_id,)).rowcount > 0

    # ---- iterations -----------------------------------------------------------------------
    def start_iteration(self, run_id: int, seq: int, target: str, warmup: bool) -> int:
        with self._lock:
            return self.conn.execute(
                "INSERT INTO iterations(run_id, seq, target, warmup, started_at, status) VALUES (?, ?, ?, ?, ?, 'running')",
                (run_id, seq, target, 1 if warmup else 0, utcnow())).lastrowid

    def finish_iteration(self, iteration_id: int, *, status: str, elapsed_ms: float | None = None,
                         rows: int | None = None, sql_id: str | None = None, child_number: int | None = None,
                         plan_hash_value: int | None = None, error: str | None = None,
                         values: dict[str, dict[str, float]] | None = None,
                         calibration: dict[str, dict[str, float]] | None = None) -> None:
        with self._lock, _Tx(self.conn):
            self.conn.execute(
                "UPDATE iterations SET status = ?, elapsed_ms = ?, rows = ?, sql_id = ?, child_number = ?,"
                " plan_hash_value = ?, error = ? WHERE id = ?",
                (status, elapsed_ms, rows, sql_id, child_number, plan_hash_value, error, iteration_id))
            for table, data in (("iteration_values", values), ("calibrations", calibration)):
                if data:
                    self.conn.executemany(
                        f"INSERT INTO {table}(iteration_id, kind, name, value) VALUES (?, ?, ?, ?)",
                        [(iteration_id, k, n, v) for k, names in data.items() for n, v in names.items()])

    def iterations(self, run_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM iterations WHERE run_id = ? ORDER BY seq", (run_id,)).fetchall()
        return [{**dict(r), "warmup": bool(r["warmup"])} for r in rows]

    def iteration_values(self, run_id: int, table: str = "iteration_values") -> dict[int, dict[str, dict[str, float]]]:
        """iteration id -> kind -> name -> value."""
        if table not in ("iteration_values", "calibrations"):
            raise ValueError(table)
        out: dict[int, dict[str, dict[str, float]]] = {}
        for r in self.conn.execute(
                f"SELECT v.iteration_id, v.kind, v.name, v.value FROM {table} v"
                " JOIN iterations i ON i.id = v.iteration_id WHERE i.run_id = ?", (run_id,)):
            out.setdefault(r[0], {}).setdefault(r[1], {})[r[2]] = r[3]
        return out

    # ---- plans ----------------------------------------------------------------------------
    def save_plan(self, run_id: int, target: str, phv: int, child: int | None, fmt: str, text: str) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO plans(run_id, target, plan_hash_value, child_number, format, plan_text)"
                " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(run_id, target, plan_hash_value) DO NOTHING",
                (run_id, target, phv, child, fmt, text))

    def plans(self, run_id: int) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM plans WHERE run_id = ? ORDER BY target, plan_hash_value", (run_id,))]

    # ---- setup jobs -----------------------------------------------------------------------
    def create_job(self, targets: str, options: dict, ddl: str) -> int:
        with self._lock:
            return self.conn.execute(
                "INSERT INTO setup_jobs(created_at, targets, options_json, ddl, status) VALUES (?, ?, ?, ?, 'running')",
                (utcnow(), targets, json.dumps(options), ddl)).lastrowid

    def finish_job(self, job_id: int, status: str, result: dict) -> None:
        with self._lock:
            self.conn.execute("UPDATE setup_jobs SET status = ?, result_json = ?, finished_at = ? WHERE id = ?",
                              (status, json.dumps(result), utcnow(), job_id))

    def interrupt_jobs(self) -> int:
        with self._lock:
            return self.conn.execute("UPDATE setup_jobs SET status = 'interrupted', finished_at = ? "
                                     "WHERE status = 'running'", (utcnow(),)).rowcount

    @staticmethod
    def _job(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        d = dict(row)
        d["options"] = json.loads(d.pop("options_json"))
        d["result"] = json.loads(d.pop("result_json")) if d["result_json"] else None
        return d

    def get_job(self, job_id: int) -> dict[str, Any] | None:
        return self._job(self.conn.execute("SELECT * FROM setup_jobs WHERE id = ?", (job_id,)).fetchone())

    def list_jobs(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM setup_jobs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [self._job(r) for r in rows]

    # ---- event replay ---------------------------------------------------------------------
    def add_event(self, owner: str, seq: int, payload: dict) -> None:
        with self._lock:
            self.conn.execute("INSERT INTO job_events(owner, seq, ts, payload_json) VALUES (?, ?, ?, ?)",
                              (owner, seq, utcnow(), json.dumps(payload)))

    def events(self, owner: str, after: int = 0) -> list[dict]:
        return [{**json.loads(r[1]), "eid": r[0]} for r in self.conn.execute(
            "SELECT seq, payload_json FROM job_events WHERE owner = ? AND seq > ? ORDER BY seq", (owner, after))]


class _Tx:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def __enter__(self):
        self.conn.execute("BEGIN")
        return self.conn

    def __exit__(self, exc_type, *_):
        self.conn.execute("ROLLBACK" if exc_type else "COMMIT")
