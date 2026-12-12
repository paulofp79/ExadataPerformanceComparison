"""Synthetic but realistic EF and HD systems, so the whole UI works with no database.

The two profiles differ where real all-flash and hard-disk Exadata systems differ: cell single block
physical read latency (about 0.2 ms on EF, 3 to 8 ms on HD), flash cache hit ratio and cell model.
Milestone 2 adds the per-iteration statistics model on top of these profiles.
"""
from __future__ import annotations

import hashlib
import random
import re
import time
from dataclasses import dataclass

from ..engine import sqltext
from ..engine.sqltext import sql_hash
from .oracle_source import warnings_for
from .sql import plan_format as sql_plan_format
from .source import (ACCESS_CHECKS, CursorInfo, IterationRaw, IterationSpec, Parameter, Segment, SegmentInfo,
                     SourceError,
                     StatementCallback, Target, TargetInfo)


@dataclass(frozen=True)
class DemoProfile:
    db_name: str
    hosts: tuple[str, ...]
    cells: int
    cell_model: str
    cell_version: str
    single_block_ms: tuple[float, float]     # cell single block physical read: (typical, worst)
    multiblock_ms: tuple[float, float]       # cell multiblock physical read
    flash_hit: float                         # share of single block reads served from flash


PROFILES: dict[Target, DemoProfile] = {
    "ef": DemoProfile(db_name="EFDB", hosts=("exaef01db01", "exaef01db02"), cells=3,
                      cell_model="Oracle Corporation ORACLE SERVER X10-2L_EXTREME_FLASH",
                      cell_version="24.1.6.0.0.241010", single_block_ms=(0.18, 0.35),
                      multiblock_ms=(0.6, 1.4), flash_hit=0.995),
    "hd": DemoProfile(db_name="HDDB", hosts=("exahd01db01", "exahd01db02"), cells=3,
                      cell_model="Oracle Corporation ORACLE SERVER X10-2L_HIGH_CAPACITY",
                      cell_version="24.1.6.0.0.241010", single_block_ms=(3.0, 8.0),
                      multiblock_ms=(9.0, 22.0), flash_hit=0.62),
}


class DemoSource:
    mode = "demo"

    def __init__(self, target: Target, sleep_scale: float = 1.0):
        self.target = target
        self.profile = PROFILES[target]
        self.sleep_scale = sleep_scale   # demo iterations pause briefly so live progress is visible; 0 in tests
        self.tables: dict[tuple[str, str], dict] = {}   # what demo Setup scripts created

    def probe(self) -> TargetInfo:
        p = self.profile
        info = TargetInfo(
            target=self.target, mode="demo", user="EXACMP", dsn=f"{p.hosts[0]}-scan:1521/{p.db_name.lower()}_svc",
            sysdba=False, version="19.25.0.0.0", db_name=p.db_name, instance=f"{p.db_name.lower()}1",
            host=p.hosts[0], rac_instances=len(p.hosts), cells=p.cells,
            cell_version=p.cell_version, cell_model=p.cell_model,
            statistics_level="ALL", access={k: True for k in ACCESS_CHECKS},
        )
        info.warnings = warnings_for(info)
        return info

    def run_iteration(self, spec: IterationSpec) -> IterationRaw:
        return _run_iteration(self, spec)

    def run_script(self, statements: list[str], on_statement: StatementCallback) -> None:
        _run_script(self, statements, on_statement)

    def segment_info(self, owner: str, table: str) -> SegmentInfo:
        return _segment_info(self, owner, table)

    def parameters(self) -> list[Parameter]:
        return _parameters(self.target)

    def cancel(self) -> None:
        pass

    def close(self) -> None:
        pass


# ---------------------------------------------------------------------------------------------------
# Measured iterations: a small physical model of the two systems
# ---------------------------------------------------------------------------------------------------
BLOCK = 8192
_AGGREGATE = re.compile(r"^\s*SELECT\s+(?:/\*.*?\*/\s*)?(COUNT|SUM|MIN|MAX|AVG)\s*\(", re.I | re.S)
_INDEX_PATH = re.compile(r"=\s*:\w+|/\*\+[^*]*\bINDEX\b|\bBETWEEN\s+:\w+", re.I)

# What one snapshot query costs in a session (subtracted by the engine's calibration).
SNAPSHOT_COST = {
    "stat": {"session logical reads": 6, "consistent gets": 6, "user calls": 3, "execute count": 1,
             "SQL*Net roundtrips to/from client": 2, "bytes sent via SQL*Net to client": 9800,
             "sorts (memory)": 1, "recursive calls": 1},
    "time": {"DB time": 900, "sql execute elapsed time": 700, "DB CPU": 600},
    "event_waits": {"SQL*Net message from client": 2},
    "event_us": {"SQL*Net message from client": 120},
}


def _h(*parts) -> int:
    return int.from_bytes(hashlib.sha1("|".join(map(str, parts)).encode()).digest()[:8], "big")


def _sql_id(text: str) -> str:
    alphabet = "0123456789abcdfghjkmnpqrstuvwxyz"
    n = _h(text)
    return "".join(alphabet[(n >> (5 * i)) & 31] for i in range(13))


def _add(snap: dict, extra: dict, rng: random.Random | None = None) -> dict:
    out = {k: dict(v) for k, v in snap.items()}
    for k, names in extra.items():
        for n, v in names.items():
            noise = rng.choice((0, 0, 0, 1)) if rng is not None and k == "stat" and v > 1 else 0
            out.setdefault(k, {})[n] = out.get(k, {}).get(n, 0.0) + float(v) + noise
    return out


class _Workload:
    """Same logical work on both sides (same SQL, same table); only the physics differs."""

    def __init__(self, sql: str):
        s = sql_hash(sql)
        self.index_path = bool(_INDEX_PATH.search(sql))
        self.aggregate = bool(_AGGREGATE.match(sqltext.clean(sql)))
        r = random.Random(_h("table", s))
        self.blocks = r.randrange(180_000, 1_600_000)                  # table size in blocks
        self.si_saved = r.choice((0.0, 0.0, 0.18, 0.42, 0.66))          # storage index savings
        self.selectivity = r.uniform(0.02, 0.09)                       # bytes returned / bytes scanned
        self.rows = r.randrange(800, 24_000) if self.index_path else r.randrange(30_000, 2_500_000)
        self.plan_seed = s


def _demo_plan(w: _Workload, fmt: str, sql_id: str, child: int, phv: int, a_time_s: float, reads: int) -> str:
    def t(sec: float) -> str:
        h, rem = divmod(sec, 3600)
        m, s = divmod(rem, 60)
        return f"{int(h):02d}:{int(m):02d}:{s:05.2f}"
    actual = fmt.startswith("ALLSTATS")
    hdr = [f"SQL_ID  {sql_id}, child number {child}", "-" * 40, "", f"Plan hash value: {phv}", ""]
    if w.index_path:
        lines = [(0, "SELECT STATEMENT", "", w.rows), (1, " TABLE ACCESS BY INDEX ROWID BATCHED", "T_EXACMP", w.rows),
                 (2, "  INDEX RANGE SCAN", "T_EXACMP_IX1", w.rows)]
        pred = ["   2 - access(\"C1\"=:B1)"]
    else:
        lines = [(0, "SELECT STATEMENT", "", 1), (1, " SORT AGGREGATE", "", 1),
                 (2, "  TABLE ACCESS STORAGE FULL", "T_EXACMP", w.rows)]
        pred = ["   2 - storage(\"PAD\" LIKE '%X%')", "       filter(\"PAD\" LIKE '%X%')"]
    if actual:
        head = "| Id  | Operation                            | Name         | Starts | E-Rows | A-Rows |   A-Time   | Buffers | Reads  |"
        rows = [f"| {i:>3} | {op:<36} | {nm:<12} |      1 | {er:>6} | {er:>6} | {t(a_time_s)} | "
                f"{w.blocks if not w.index_path else w.rows * 3:>7} | {reads:>6} |" for i, op, nm, er in lines]
    else:
        head = "| Id  | Operation                            | Name         | Rows  | Bytes | Cost (%CPU)| Time     |"
        rows = [f"| {i:>3} | {op:<36} | {nm:<12} | {er:>5} |  {er * 3 // 1000 + 1:>3}K| {w.blocks // 900 + 2:>6} (1)| 00:00:01 |"
                for i, op, nm, er in lines]
    sep = "-" * len(head)
    return "\n".join(hdr + [sep, head, sep, *rows, sep, "", "Predicate Information (identified by operation id):",
                            "---------------------------------------------------", "", *pred, ""])


def _run_iteration(self: "DemoSource", spec: IterationSpec) -> IterationRaw:
    p = self.profile
    w = _Workload(spec.sql)
    rng = random.Random(_h(self.target, spec.run_id, spec.seq, w.plan_seed))
    tagged = sqltext.prepare(spec.sql, spec.run_id, spec.seq, count_only=spec.count_only,
                             gather_stats=spec.gather_stats)
    warm = not spec.flush_cache and spec.seq > 2          # second round on: part of the index path is cached
    work: dict[str, dict[str, float]] = {"stat": {}, "time": {}, "event_waits": {}, "event_us": {}}
    st, ev_n, ev_us = work["stat"], work["event_waits"], work["event_us"]
    result_rows = 1 if w.aggregate else w.rows             # rows the user's SQL returns
    rows_out = 1 if spec.count_only else result_rows     # rows actually fetched
    if w.index_path:
        gets = w.rows * 3
        reads = int(w.rows * 0.92 * (0.35 if warm else 1.0))
        # each system has its own typical latency for this table; iterations vary around it by +-8%
        lat_ms = random.Random(_h("lat", self.target, w.plan_seed)).uniform(*p.single_block_ms) * rng.uniform(0.92, 1.08)
        io_ms = reads * lat_ms
        cpu_ms = gets * 0.0016 * rng.uniform(0.95, 1.08)
        hits = int(reads * (p.flash_hit if self.target == "ef" else rng.uniform(0.08, 0.3)))
        st.update({"consistent gets": gets, "session logical reads": gets, "physical reads": reads,
                   "physical read requests": reads, "physical read total IO requests": reads,
                   "physical read total bytes": reads * BLOCK, "physical read bytes": reads * BLOCK,
                   "cell flash cache read hits": hits, "index fetch by key": 1,
                   "table fetch by rowid": w.rows, "buffer is not pinned count": gets // 2})
        ev_n["cell single block physical read"] = reads
        ev_us["cell single block physical read"] = io_ms * 1000
        eligible = returned = saved = 0.0
        phys_bytes = reads * BLOCK
    else:
        scanned = w.blocks * BLOCK
        saved = scanned * w.si_saved * rng.uniform(0.97, 1.0)
        read_bytes = scanned - saved
        returned = read_bytes * w.selectivity * rng.uniform(0.97, 1.03)
        # smart scan throughput for this table across 3 cells (MB/s): flash vs disks (+ flash cache share)
        mbps = rng.uniform(19_000, 23_000) if self.target == "ef" else rng.uniform(4_200, 6_100)
        io_ms = read_bytes / 1e6 / mbps * 1000 + rng.uniform(2, 6)
        cpu_ms = returned / 1e6 * 0.9 + w.rows * 0.00008
        mb_req = int(read_bytes / (1024 * 1024)) + 1
        st.update({"consistent gets": w.blocks, "consistent gets direct": w.blocks, "session logical reads": w.blocks,
                   "physical reads": int(read_bytes / BLOCK), "physical reads direct": int(read_bytes / BLOCK),
                   "physical read total IO requests": mb_req, "physical read total multi block requests": mb_req,
                   "physical read requests": mb_req, "physical read total bytes": read_bytes,
                   "physical read bytes": read_bytes, "cell scans": 1, "table scans (long tables)": 1,
                   "table scans (direct read)": 1,
                   "cell physical IO bytes eligible for predicate offload": scanned,
                   "cell physical IO bytes eligible for smart IOs": scanned,
                   "cell physical IO interconnect bytes returned by smart scan": returned,
                   "cell physical IO bytes saved by storage index": saved,
                   "cell flash cache read hits": int(mb_req * (p.flash_hit if self.target == "ef" else 0.31)),
                   "cell physical IO interconnect bytes": returned + 4096 * mb_req // 64})
        waits = max(3, int(io_ms / 1.7))
        ev_n["cell smart table scan"] = waits
        ev_us["cell smart table scan"] = io_ms * 1000
        eligible, phys_bytes = scanned, read_bytes
    trips = 1 + (0 if spec.count_only else rows_out // max(1, spec.arraysize))
    net_ms = trips * rng.uniform(0.08, 0.14)
    ev_n["SQL*Net message from client"] = trips
    ev_us["SQL*Net message from client"] = net_ms * 1000
    hard_parse_ms = rng.uniform(1.5, 3.5)
    elapsed_ms = io_ms + cpu_ms + net_ms + hard_parse_ms + rng.uniform(0.2, 1.2)
    st.update({"CPU used by this session": round(cpu_ms / 10), "parse count (hard)": 1, "parse count (total)": 1,
               "execute count": 1, "user calls": 3 + trips, "SQL*Net roundtrips to/from client": trips,
               "sorts (memory)": 0 if w.index_path else 1})
    db_us = (elapsed_ms - net_ms) * 1000
    work["time"] = {"DB time": db_us, "DB CPU": cpu_ms * 1000, "sql execute elapsed time": db_us - hard_parse_ms * 1000,
                    "parse time elapsed": hard_parse_ms * 1000, "hard parse elapsed time": hard_parse_ms * 900}

    base_rng = random.Random(_h("base", self.target, spec.run_id, spec.seq))
    base = {k: {n: float(base_rng.randrange(50, 5000)) for n in names} for k, names in
            {"stat": list(SNAPSHOT_COST["stat"]) + list(st), "time": list(work["time"]) + ["DB CPU"],
             "event_waits": list(ev_n), "event_us": list(ev_us)}.items()}
    calib = [base]
    for _ in range(3):
        calib.append(_add(calib[-1], SNAPSHOT_COST, rng))
    after = _add(_add(calib[-1], work), SNAPSHOT_COST, rng)

    sql_id = _sql_id(tagged)
    phv = _h("phv", w.plan_seed, w.index_path) % 4_000_000_000
    fmt = sql_plan_format("ALL", spec.gather_stats)
    reads_plan = int(st.get("physical reads", 0))
    plan = _demo_plan(w, fmt, sql_id, 0, phv, elapsed_ms / 1000, reads_plan)
    cursor = CursorInfo(sql_id=sql_id, child_number=0, plan_hash_value=phv, sqlio={
        "physical_read_bytes": phys_bytes, "physical_read_requests": st.get("physical read total IO requests", 0),
        "io_cell_offload_eligible_bytes": eligible,
        "io_interconnect_bytes": returned + (0 if eligible else phys_bytes),
        "io_cell_uncompressed_bytes": eligible, "io_cell_offload_returned_bytes": returned,
        "buffer_gets": st["consistent gets"], "disk_reads": st.get("physical reads", 0),
        "cpu_time": cpu_ms * 1000, "elapsed_time": db_us, "user_io_wait_time": io_ms * 1000, "executions": 1})
    if self.sleep_scale:
        time.sleep(min(2.5, 0.4 + elapsed_ms / 1000 * 0.1) * self.sleep_scale)
    return IterationRaw(elapsed_ms=round(elapsed_ms, 3), rows=result_rows if spec.count_only else rows_out,
                        calibration=calib, after=after, cursor=cursor, plan_format=fmt, plan_text=plan,
                        notes=["buffer cache flushed on this instance"] if spec.flush_cache else [])


# ---------------------------------------------------------------------------------------------------
# Setup: a tiny interpreter for the generated script, so the Setup page works on demo data
# ---------------------------------------------------------------------------------------------------
_RATIO = {"NOCOMPRESS": 1.0, "ADVANCED": 0.55, "QUERY LOW": 0.3, "QUERY HIGH": 0.12, "ARCHIVE LOW": 0.1,
          "ARCHIVE HIGH": 0.06}
_NAME = r'"?(\w+)"?(?:\."?(\w+)"?)?'


def _owner_table(m: re.Match, default_owner: str = "EXACMP") -> tuple[str, str]:
    a, b = m.group(1).upper(), (m.group(2) or "").upper()
    return (a, b) if b else (default_owner, a)


def _run_script(self: "DemoSource", statements: list[str], on_statement: StatementCallback) -> None:
    for i, stmt in enumerate(statements):
        if not on_statement(i, "started"):
            raise SourceError("cancelled")
        u = " ".join(stmt.split()).upper()
        rowcount = 0
        pause = 0.15
        if m := re.search(r"DROP TABLE " + _NAME, u):
            self.tables.pop(_owner_table(m), None)
        elif m := re.match(r"CREATE TABLE " + _NAME, u):
            key = _owner_table(m)
            comp = next((k for k in ("QUERY LOW", "QUERY HIGH", "ARCHIVE LOW", "ARCHIVE HIGH", "ADVANCED")
                         if f"COMPRESS FOR {k}" in u or (k == "ADVANCED" and "COMPRESS ADVANCED" in u)), "NOCOMPRESS")
            pad = re.search(r"PAD VARCHAR2\((\d+)\)", u)
            fc = re.search(r"CELL_FLASH_CACHE (\w+)", u)
            self.tables[key] = {"rows": 0, "pad": int(pad.group(1)) if pad else 100, "compression": comp,
                                "flash": fc.group(1) if fc else "DEFAULT", "indexes": [], "analyzed": False}
        elif m := re.match(r"INSERT .*?INTO " + _NAME, u):
            t = self.tables.get(_owner_table(m))
            n = re.search(r"ROWNUM <= (\d+)", u)
            if t is None:
                raise SourceError("ORA-00942: table or view does not exist")
            rowcount = int(n.group(1)) if n else 1000
            t["rows"] += rowcount
            pause = 1.6 if self.target == "ef" else 2.6
        elif m := re.match(r"CREATE INDEX " + _NAME + r" ON " + _NAME, u):
            idx_owner, idx = _owner_table(m)
            t = self.tables.get((m.group(3).upper(), (m.group(4) or "").upper()) if m.group(4)
                                else ("EXACMP", m.group(3).upper()))
            if t is not None:
                t["indexes"].append(idx)
            pause = 0.6
        elif "GATHER_TABLE_STATS" in u:
            tn = re.search(r"TABNAME => '(\w+)'", u)
            on = re.search(r"OWNNAME => '(\w+)'", u)
            if tn and on and (on.group(1), tn.group(1)) in self.tables:
                self.tables[(on.group(1), tn.group(1))]["analyzed"] = True
            pause = 0.8
        if self.sleep_scale:
            time.sleep(pause * self.sleep_scale)
        if not on_statement(i, "done", pause * 1000.0, rowcount):
            raise SourceError("cancelled")


def _segment_info(self: "DemoSource", owner: str, table: str) -> SegmentInfo:
    t = self.tables.get((owner.upper(), table.upper()))
    if t is None:
        return SegmentInfo(owner=owner, table=table, exists=False)
    row_bytes = t["pad"] + 32
    blocks = max(8.0, float(int(t["rows"] * row_bytes * _RATIO[t["compression"]] / (BLOCK * 0.9) / 8 + 1) * 8))
    segs = [Segment(name=table.upper(), type="TABLE", bytes=blocks * BLOCK, blocks=blocks)]
    for idx in t["indexes"]:
        ib = max(8.0, float(int(t["rows"] * 22 / (BLOCK * 0.9) / 8 + 1) * 8))
        segs.append(Segment(name=idx, type="INDEX", bytes=ib * BLOCK, blocks=ib))
    comp = t["compression"]
    return SegmentInfo(
        owner=owner, table=table, exists=True, num_rows=float(t["rows"]) if t["analyzed"] else None,
        last_analyzed="2026-01-01 00:00:00" if t["analyzed"] else None,
        compression="DISABLED" if comp == "NOCOMPRESS" else "ENABLED",
        compress_for=None if comp == "NOCOMPRESS" else comp, cell_flash_cache=t["flash"], segments=segs,
        total_bytes=sum(x.bytes for x in segs), total_blocks=sum(x.blocks for x in segs), table_blocks=blocks)



# ---------------------------------------------------------------------------------------------------
# Init parameters: mostly alike, with a few realistic differences so the comparison has something to show
# ---------------------------------------------------------------------------------------------------
_G = 1024 ** 3
# name: (EF, HD); a value is (VALUE, DISPLAY_VALUE, isdefault) or None when not set / not shown
_PARAMS: dict[str, tuple] = {
    "sga_max_size": ((str(64 * _G), "64G", False), (str(60 * _G), "60G", False)),
    "sga_target": ((str(64 * _G), "64G", False), (str(60 * _G), "60G", False)),
    "memory_target": (("0", "0", True), ("0", "0", True)),
    "memory_max_target": (("0", "0", True), ("0", "0", True)),
    "db_cache_size": (("0", "0", True), (str(8 * _G), "8G", False)),
    "shared_pool_size": (("0", "0", True), ("0", "0", True)),
    "large_pool_size": (("0", "0", True), ("0", "0", True)),
    "inmemory_size": (("0", "0", True), ("0", "0", True)),
    "pga_aggregate_target": ((str(16 * _G), "16G", False), (str(16 * _G), "16G", False)),
    "pga_aggregate_limit": ((str(32 * _G), "32G", False), (str(32 * _G), "32G", False)),
    "use_large_pages": (("ONLY", "ONLY", False), ("ONLY", "ONLY", False)),
    "db_big_table_cache_percent_target": (("0", "0", True), ("0", "0", True)),
    "cpu_count": (("48", "48", False), ("48", "48", False)),
    "cpu_min_count": (("48", "48", True), ("48", "48", True)),
    "resource_manager_plan": (("", "", True), ("DEFAULT_PLAN", "DEFAULT_PLAN", False)),
    "processes": (("2000", "2000", False), ("2000", "2000", False)),
    "sessions": (("3024", "3024", True), ("3024", "3024", True)),
    "db_writer_processes": (("8", "8", True), ("4", "4", False)),
    "dbwr_io_slaves": (("0", "0", True), ("0", "0", True)),
    "session_cached_cursors": (("50", "50", True), ("50", "50", True)),
    "open_cursors": (("1000", "1000", False), ("1000", "1000", False)),
    "parallel_max_servers": (("480", "480", True), ("240", "240", False)),
    "parallel_min_servers": (("96", "96", True), ("96", "96", True)),
    "parallel_servers_target": (("192", "192", True), ("192", "192", True)),
    "parallel_degree_policy": (("MANUAL", "MANUAL", True), ("MANUAL", "MANUAL", True)),
    "parallel_degree_limit": (("CPU", "CPU", True), ("CPU", "CPU", True)),
    "parallel_threads_per_cpu": (("1", "1", True), ("1", "1", True)),
    "parallel_force_local": (("FALSE", "FALSE", True), ("FALSE", "FALSE", True)),
    "parallel_min_time_threshold": (("AUTO", "AUTO", True), ("AUTO", "AUTO", True)),
    "parallel_adaptive_multi_user": (("FALSE", "FALSE", True), ("FALSE", "FALSE", True)),
    "optimizer_features_enable": (("19.1.0", "19.1.0", True), ("19.1.0", "19.1.0", True)),
    "optimizer_mode": (("ALL_ROWS", "ALL_ROWS", True), ("ALL_ROWS", "ALL_ROWS", True)),
    "optimizer_index_cost_adj": (("100", "100", True), ("100", "100", True)),
    "optimizer_index_caching": (("0", "0", True), ("0", "0", True)),
    "optimizer_adaptive_plans": (("TRUE", "TRUE", True), ("TRUE", "TRUE", True)),
    "optimizer_adaptive_statistics": (("FALSE", "FALSE", True), ("FALSE", "FALSE", True)),
    "optimizer_dynamic_sampling": (("2", "2", True), ("2", "2", True)),
    "cursor_sharing": (("EXACT", "EXACT", True), ("EXACT", "EXACT", True)),
    "result_cache_mode": (("MANUAL", "MANUAL", True), ("MANUAL", "MANUAL", True)),
    "statistics_level": (("ALL", "ALL", False), ("ALL", "ALL", False)),
    "compatible": (("19.0.0", "19.0.0", False), ("19.0.0", "19.0.0", False)),
    "db_block_size": (("8192", "8192", False), ("8192", "8192", False)),
    "db_file_multiblock_read_count": (("128", "128", True), ("128", "128", True)),
    "cell_offload_processing": (("TRUE", "TRUE", True), ("TRUE", "TRUE", True)),
    "cell_offload_plan_display": (("AUTO", "AUTO", True), ("AUTO", "AUTO", True)),
    "filesystemio_options": (("setall", "setall", False), ("setall", "setall", False)),
    "disk_asynch_io": (("TRUE", "TRUE", True), ("TRUE", "TRUE", True)),
    "db_keep_cache_size": (("0", "0", True), ("0", "0", True)),
    "db_recycle_cache_size": (("0", "0", True), ("0", "0", True)),
}


def _parameters(target: Target) -> list[Parameter]:
    i = 0 if target == "ef" else 1
    from .sql import PARAMETER_NAMES
    return [Parameter(name=n, value=_PARAMS[n][i][0], display=_PARAMS[n][i][1], is_default=_PARAMS[n][i][2])
            for n in PARAMETER_NAMES if n in _PARAMS and _PARAMS[n][i] is not None]
