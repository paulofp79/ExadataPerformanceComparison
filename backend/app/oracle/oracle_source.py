"""A real Oracle database, through python-oracledb (thin by default, thick with --thick).

One small pool per target serves probes, V$SQL lookups and plans. Each measured iteration (milestone 2)
uses its own fresh standalone session. Every round trip has a call_timeout.
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

import oracledb

from ..engine import sqltext
from . import sql as Q
from .source import (ACCESS_CHECKS, ConnectParams, CursorInfo, IterationRaw, IterationSpec, Segment, SegmentInfo,
                     Parameter, SourceError, StatementCallback, Target, TargetInfo)

log = logging.getLogger("exacompare.oracle")

# CLOBs (V$CELL_CONFIG XML, plans) come back as str.
oracledb.defaults.fetch_lobs = False

# errors meaning "this session is dead" -> retry once on a fresh session (same list as HotBlocks)
RECONNECT_ERRORS = {"DPY-1001", "DPY-4011", "ORA-01012", "ORA-02396", "ORA-03113", "ORA-03114", "ORA-03135"}

_thick_lock = threading.Lock()
_thick_initialised = False


def init_thick(lib_dir: str | None = None) -> None:
    """Oracle Client libraries can only be loaded once per process."""
    global _thick_initialised
    with _thick_lock:
        if not _thick_initialised:
            oracledb.init_oracle_client(lib_dir=lib_dir)
            _thick_initialised = True


def error_code(exc: BaseException) -> str:
    arg = exc.args[0] if getattr(exc, "args", None) else None
    return getattr(arg, "full_code", "") or ""


def _snapshot(cur) -> dict[str, dict[str, float]]:
    """One SNAPSHOT round trip -> {kind: {name: value}}."""
    cur.execute(Q.SNAPSHOT)
    snap: dict[str, dict[str, float]] = {"stat": {}, "time": {}, "event_waits": {}, "event_us": {}}
    for kind, name, value in cur:
        snap[kind][name] = float(value)
    return snap


class OracleSource:
    mode = "oracle"

    def __init__(self, target: Target, params: ConnectParams, *, thick: bool = False, lib_dir: str | None = None,
                 call_timeout_ms: int = 600_000, pool_max: int = 3, connect: bool = True):
        self.target = target
        self.user, self.dsn, self.sysdba = params.user, params.dsn, params.sysdba
        self._call_timeout = call_timeout_ms
        self._params: dict[str, Any] = {"user": params.user, "password": params.password, "dsn": params.dsn,
                                        "tcp_connect_timeout": 15}
        if params.config_dir:
            self._params["config_dir"] = params.config_dir
            self._params["wallet_location"] = params.config_dir
        if params.wallet_password:
            self._params["wallet_password"] = params.wallet_password
        if params.sysdba:
            self._params["mode"] = oracledb.AUTH_MODE_SYSDBA
        if thick:
            init_thick(lib_dir)
        self.version = "?"
        self.statistics_level: str | None = None
        self._current = None
        self._pool = None
        if connect:
            try:
                self._pool = self._create_pool(pool_max)
            except OSError as exc:
                raise SourceError(f"Cannot reach {self.dsn}: {exc.strerror or exc}") from exc

    def _create_pool(self, pool_max: int):
        return oracledb.create_pool(**self._params, min=1, max=pool_max, increment=1,
                                    getmode=oracledb.POOL_GETMODE_WAIT, ping_interval=60)

    # ------------------------------------------------------------------ infra
    def close(self) -> None:
        try:
            if self._pool is not None:
                self._pool.close(force=True)
        except Exception:  # noqa: BLE001
            pass
        self._pool = None
        self._params.pop("password", None)

    @contextmanager
    def _session(self, action: str = "query") -> Iterator[Any]:
        try:
            conn = self._pool.acquire()
        except OSError as exc:      # DNS / network errors surface raw from the thin driver
            raise SourceError(f"Cannot reach {self.dsn}: {exc.strerror or exc}") from exc
        try:
            conn.module = "ExaCompare"
            conn.action = action[:32]
            conn.client_info = f"ExaCompare {self.target.upper()}"
            conn.call_timeout = self._call_timeout
            self.version = conn.version
            yield conn
        finally:
            try:
                self._pool.release(conn)
            except Exception:  # noqa: BLE001
                pass

    def _query(self, sql: str, binds: dict | None = None, action: str = "query") -> list[dict[str, Any]]:
        for attempt in (1, 2):
            try:
                with self._session(action) as conn, conn.cursor() as cur:
                    cur.execute(sql, binds or {})
                    cols = [d[0].lower() for d in cur.description]
                    return [dict(zip(cols, r)) for r in cur]
            except oracledb.DatabaseError as exc:
                if attempt == 2 or error_code(exc) not in RECONNECT_ERRORS:
                    raise
                log.warning("%s: session lost (%s), retrying on a fresh session", self.target, error_code(exc))
        return []

    def _try(self, sql: str, action: str = "probe") -> list[dict[str, Any]] | None:
        try:
            return self._query(sql, action=action)
        except oracledb.DatabaseError:
            return None

    # ------------------------------------------------------------------ probe
    def probe(self) -> TargetInfo:
        ident = self._query(Q.IDENTITY, action="probe")[0]
        access = {}
        for name in ACCESS_CHECKS:
            if name in Q.VIEW_PROBES:
                access[name] = self._try(Q.VIEW_PROBES[name]) is not None
        xp = self._try(Q.XPLAN_PROBE)
        access["dbms_xplan"] = xp is not None and Q.xplan_ok([r["plan_table_output"] or "" for r in xp])
        priv = self._try(Q.ALTER_SYSTEM_PRIV)
        access["alter_system"] = bool(priv and priv[0]["n"])
        access = {k: access.get(k, False) for k in ACCESS_CHECKS}

        rac = self._try(Q.RAC_INSTANCES)
        cells = self._try(Q.CELL_COUNT) if access["v$cell"] else None
        conf = self._try(Q.CELL_CONFIG) if access["v$cell_config"] else None
        stl = self._try(Q.STATISTICS_LEVEL)
        info = TargetInfo(
            target=self.target, mode="oracle", user=self.user, dsn=self.dsn, sysdba=self.sysdba,
            version=self.version, db_name=ident["db_name"] or "?", instance=ident["instance"] or "?",
            host=ident["host"] or "?", rac_instances=int(rac[0]["n"]) if rac else 1,
            cells=int(cells[0]["n"]) if cells else 0,
            cell_version=Q.cell_versions([r["confval"] for r in conf]) if conf else None,
            cell_model=Q.cell_models([r["confval"] for r in conf]) if conf else None,
            statistics_level=(stl[0]["value"] if stl else None), access=access,
        )
        info.warnings = warnings_for(info)
        self.statistics_level = info.statistics_level
        return info

    # ------------------------------------------------------------------ measured iterations
    def run_iteration(self, spec: IterationSpec) -> IterationRaw:
        """Fresh standalone session -> ALTER SESSIONs -> optional flush -> calibration snapshots -> query ->
        snapshot -> V$SQL + DISPLAY_CURSOR, all in that one session. Then the session is closed."""
        sql = sqltext.prepare(spec.sql, spec.run_id, spec.seq, count_only=spec.count_only,
                              gather_stats=spec.gather_stats)
        binds = {b.name: b.python_value() for b in spec.binds}
        notes: list[str] = []
        try:
            conn = oracledb.connect(**self._params)
        except OSError as exc:
            raise SourceError(f"Cannot reach {self.dsn}: {exc.strerror or exc}") from exc
        self._current = conn
        try:
            conn.module, conn.action = "ExaCompare", f"run {spec.run_id} iter {spec.seq}"[:32]
            conn.client_info = f"ExaCompare {self.target.upper()}"
            conn.call_timeout = self._call_timeout
            with conn.cursor() as cur:
                for stmt in spec.alter_session:
                    cur.execute(stmt)
                if spec.flush_cache:
                    cur.execute(Q.FLUSH_BUFFER_CACHE)
                    notes.append("buffer cache flushed on this instance")
                calib = [_snapshot(cur) for _ in range(Q.CALIBRATION_SNAPSHOTS)]
                cur.arraysize = cur.prefetchrows = spec.arraysize
                t0 = time.perf_counter()
                cur.execute(sql, binds)
                rows = 0
                while batch := cur.fetchmany(spec.arraysize):
                    rows = int(batch[0][0] or 0) if spec.count_only else rows + len(batch)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                after = _snapshot(cur)
                cursor = CursorInfo()
                cur.execute(Q.CURSOR, {"tag": f"/* {sqltext.tag(spec.run_id, spec.seq)} */%"})
                cols = [d[0].lower() for d in cur.description]
                row = cur.fetchone()
                plan_text = fmt = None
                if row is None:
                    notes.append("cursor not found in V$SQL (aged out, or no access)")
                else:
                    r = dict(zip(cols, row))
                    cursor = CursorInfo(sql_id=r["sql_id"], child_number=r["child_number"],
                                        plan_hash_value=r["plan_hash_value"],
                                        sqlio={c: float(r[c] or 0) for c in Q.SQLIO_COLUMNS})
                    fmt = Q.plan_format(self.statistics_level, spec.gather_stats)
                    try:
                        cur.execute(Q.PLAN, {"sql_id": cursor.sql_id, "child": cursor.child_number, "fmt": fmt})
                        plan_text = "\n".join((x[0] or "") for x in cur)
                    except oracledb.DatabaseError as exc:
                        notes.append(f"no plan: {str(exc).splitlines()[0]}")
            return IterationRaw(elapsed_ms=elapsed_ms, rows=rows, calibration=calib, after=after, cursor=cursor,
                                plan_format=fmt, plan_text=plan_text, notes=notes)
        finally:
            self._current = None
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ setup
    def run_script(self, statements: list[str], on_statement: StatementCallback) -> None:
        """All statements in one fresh session (ALTER SESSION ENABLE PARALLEL DML must stick). No call
        timeout: a 100 GB load can take a while; Cancel interrupts it."""
        try:
            conn = oracledb.connect(**self._params)
        except OSError as exc:
            raise SourceError(f"Cannot reach {self.dsn}: {exc.strerror or exc}") from exc
        self._current = conn
        try:
            conn.module, conn.action, conn.client_info = "ExaCompare", "setup", f"ExaCompare {self.target.upper()}"
            with conn.cursor() as cur:
                for i, stmt in enumerate(statements):
                    if not on_statement(i, "started"):
                        raise SourceError("cancelled")
                    t0 = time.perf_counter()
                    cur.execute(stmt)
                    if not on_statement(i, "done", (time.perf_counter() - t0) * 1000.0, cur.rowcount):
                        raise SourceError("cancelled")
            conn.commit()
        finally:
            self._current = None
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    def segment_info(self, owner: str, table: str) -> SegmentInfo:
        binds = {"o": owner, "t": table}
        t = self._query(Q.TABLE_INFO, binds, action="segments")
        try:
            segs = self._query(Q.SEGMENTS_DBA, binds, action="segments")
        except oracledb.DatabaseError:
            segs = self._query(Q.SEGMENTS_USER, binds, action="segments")
        return segment_info_from(owner, table, t[0] if t else None, segs)

    def parameters(self) -> list[Parameter]:
        rows = self._query(Q.PARAMETERS, action="parameters")
        return parameters_from(rows)

    def cancel(self) -> None:
        conn = getattr(self, "_current", None)
        if conn is not None:
            try:
                conn.cancel()
            except Exception:  # noqa: BLE001
                pass


def warnings_for(info: TargetInfo) -> list[str]:
    w = []
    missing = [k for k, ok in info.access.items() if not ok and k not in ("alter_system",)]
    if missing:
        w.append("Cannot read: " + ", ".join(missing) + ". See sql/grants.sql.")
    if info.cells == 0:
        w.append("No storage cells visible in V$CELL: not an Exadata, or no access to V$CELL.")
    elif not info.access.get("v$cell_config", True):
        w.append("No access to V$CELL_CONFIG: the cell model and software version are unknown "
                 "(GRANT SELECT ON sys.v_$cell_config, see sql/grants.sql).")
    if (info.statistics_level or "").upper() != "ALL":
        w.append("statistics_level is not ALL: plans show estimates only unless the GATHER_PLAN_STATISTICS "
                 "hint option is on.")
    if not info.access.get("alter_system"):
        w.append("No ALTER SYSTEM: the buffer cache flush option is not available.")
    return w


def segment_info_from(owner: str, table: str, t: dict | None, segs: list[dict]) -> SegmentInfo:
    seg = [Segment(name=r["segment_name"], type=r["segment_type"], bytes=float(r["bytes"] or 0),
                   blocks=float(r["blocks"] or 0)) for r in segs]
    return SegmentInfo(
        owner=owner, table=table, exists=t is not None or bool(seg),
        num_rows=float(t["num_rows"]) if t and t["num_rows"] is not None else None,
        last_analyzed=t["last_analyzed"] if t else None, compression=t["compression"] if t else None,
        compress_for=t["compress_for"] if t else None, cell_flash_cache=t["cell_flash_cache"] if t else None,
        segments=seg, total_bytes=sum(x.bytes for x in seg), total_blocks=sum(x.blocks for x in seg),
        table_blocks=sum(x.blocks for x in seg if x.type.startswith("TABLE")))


def parameters_from(rows: list[dict]) -> list[Parameter]:
    """V$PARAMETER rows to Parameter, in PARAMETER_NAMES order. On RAC this is the connected instance."""
    by = {r["name"]: r for r in rows}
    return [Parameter(name=n, value=by[n]["value"], display=by[n]["display_value"] or by[n]["value"],
                      is_default=str(by[n]["isdefault"]).upper() == "TRUE")
            for n in Q.PARAMETER_NAMES if n in by]
