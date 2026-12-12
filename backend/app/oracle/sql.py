"""Every Oracle statement ExaCompare issues, in one place, so they are easy to review and grant for."""
from __future__ import annotations

import re

IDENTITY = """
SELECT SYS_CONTEXT('USERENV', 'DB_NAME')       AS db_name,
       SYS_CONTEXT('USERENV', 'INSTANCE_NAME') AS instance,
       SYS_CONTEXT('USERENV', 'SERVER_HOST')   AS host
  FROM dual"""

RAC_INSTANCES = "SELECT COUNT(*) AS n FROM gv$instance"

CELL_COUNT = "SELECT COUNT(*) AS n FROM v$cell"

# One row per cell; CONFVAL is an XML document holding <releaseVersion>.
CELL_CONFIG = "SELECT confval FROM v$cell_config WHERE conftype = 'CELL'"

STATISTICS_LEVEL = "SELECT value FROM v$parameter WHERE name = 'statistics_level'"

ALTER_SYSTEM_PRIV = "SELECT COUNT(*) AS n FROM session_privs WHERE privilege = 'ALTER SYSTEM'"

# DISPLAY_CURSOR on the session's own last cursor: works only with SELECT on V$SQL_PLAN, V$SESSION and
# V$SQL_PLAN_STATISTICS_ALL; without them it returns a line saying so instead of failing.
XPLAN_PROBE = "SELECT plan_table_output FROM TABLE(DBMS_XPLAN.DISPLAY_CURSOR(NULL, NULL, 'BASIC'))"

# View -> probe statement. A view counts as readable when the SELECT parses and runs.
VIEW_PROBES = {
    "v$mystat": "SELECT 1 FROM v$mystat WHERE ROWNUM = 1",
    "v$statname": "SELECT 1 FROM v$statname WHERE ROWNUM = 1",
    "v$sesstat": "SELECT 1 FROM v$sesstat WHERE ROWNUM = 1",
    "v$sess_time_model": "SELECT 1 FROM v$sess_time_model WHERE ROWNUM = 1",
    "v$session_event": "SELECT 1 FROM v$session_event WHERE ROWNUM = 1",
    "v$sql": "SELECT 1 FROM v$sql WHERE ROWNUM = 1",
    "v$cell": "SELECT 1 FROM v$cell WHERE ROWNUM = 1",
    "v$cell_config": "SELECT 1 FROM v$cell_config WHERE ROWNUM = 1",
}

_RELEASE = re.compile(r"<releaseVersion>\s*([^<\s]+)\s*</releaseVersion>", re.I)
_MODEL = re.compile(r"<makeModel>\s*([^<]+?)\s*</makeModel>", re.I)


def cell_versions(confvals: list[str | None]) -> str | None:
    """Distinct cell software versions found in V$CELL_CONFIG XML, joined with ', '."""
    found = sorted({m.group(1) for c in confvals if c for m in [_RELEASE.search(c)] if m})
    return ", ".join(found) or None


def cell_models(confvals: list[str | None]) -> str | None:
    """Distinct cell hardware models (makeModel), e.g. 'Oracle Corporation ORACLE SERVER X10-2L_EXTREME_FLASH'."""
    found = sorted({m.group(1) for c in confvals if c for m in [_MODEL.search(c)] if m})
    return ", ".join(found) or None


def xplan_ok(lines: list[str]) -> bool:
    text = "\n".join(lines).lower()
    return bool(lines) and "no select privilege" not in text and "cannot fetch plan" not in text


# ---------------------------------------------------------------------------------------------------
# Measured iterations. Everything below runs in the measuring session itself, so V$SQL and the plan come
# from the same instance that ran the query (RAC-safe without GV$ views).
# ---------------------------------------------------------------------------------------------------

# One statement, one round trip: this session's statistics, time model and non-idle wait events.
# 'SQL*Net message from client' is idle but kept: it is the fetch round-trip time the client sees.
SNAPSHOT = """
SELECT 'stat' AS kind, n.name AS name, m.value AS value
  FROM v$mystat m JOIN v$statname n ON n.statistic# = m.statistic#
 WHERE m.value <> 0
UNION ALL
SELECT 'time', t.stat_name, t.value
  FROM v$sess_time_model t
 WHERE t.sid = SYS_CONTEXT('USERENV', 'SID') AND t.value <> 0
UNION ALL
SELECT 'event_waits', e.event, e.total_waits
  FROM v$session_event e
 WHERE e.sid = SYS_CONTEXT('USERENV', 'SID')
   AND (e.wait_class <> 'Idle' OR e.event = 'SQL*Net message from client')
UNION ALL
SELECT 'event_us', e.event, e.time_waited_micro
  FROM v$session_event e
 WHERE e.sid = SYS_CONTEXT('USERENV', 'SID')
   AND (e.wait_class <> 'Idle' OR e.event = 'SQL*Net message from client')"""

CALIBRATION_SNAPSHOTS = 4     # 3 deltas; their median is what one snapshot costs

SQLIO_COLUMNS = ("physical_read_bytes", "physical_read_requests", "io_cell_offload_eligible_bytes",
                 "io_interconnect_bytes", "io_cell_uncompressed_bytes", "io_cell_offload_returned_bytes",
                 "buffer_gets", "disk_reads", "cpu_time", "elapsed_time", "user_io_wait_time", "executions")

# The tagged cursor. The tag is unique per iteration, so there is one parent cursor; take its newest child.
CURSOR = f"""
SELECT * FROM (
  SELECT sql_id, child_number, plan_hash_value, {", ".join(SQLIO_COLUMNS)}
    FROM v$sql
   WHERE sql_text LIKE :tag   -- '/* EXACMP:<run>:<iter> */%' : prefix match, so :1:3 never matches :1:30
   ORDER BY last_active_time DESC
) WHERE ROWNUM = 1"""

PLAN = "SELECT plan_table_output FROM TABLE(DBMS_XPLAN.DISPLAY_CURSOR(:sql_id, :child, :fmt))"

FLUSH_BUFFER_CACHE = "ALTER SYSTEM FLUSH BUFFER_CACHE"


def plan_format(statistics_level: str | None, gather_stats: bool) -> str:
    """ALLSTATS LAST has actual rows only when row-source statistics were collected."""
    return "ALLSTATS LAST" if gather_stats or (statistics_level or "").upper() == "ALL" else "TYPICAL"


# ---------------------------------------------------------------------------------------------------
# Setup: segment size and block count, so both sides are known to hold the same table
# ---------------------------------------------------------------------------------------------------
TABLE_INFO = """
SELECT num_rows, TO_CHAR(last_analyzed, 'YYYY-MM-DD HH24:MI:SS') AS last_analyzed, compression, compress_for,
       cell_flash_cache
  FROM all_tables WHERE owner = :o AND table_name = :t"""

_SEG = """
SELECT segment_name, segment_type, SUM(bytes) AS bytes, SUM(blocks) AS blocks
  FROM {segs}
 WHERE {own}(segment_name = :t
        OR segment_name IN (SELECT index_name FROM all_indexes WHERE table_owner = :o AND table_name = :t))
 GROUP BY segment_name, segment_type
 ORDER BY CASE WHEN segment_type LIKE 'TABLE%' THEN 0 ELSE 1 END, segment_name"""

SEGMENTS_DBA = _SEG.format(segs="dba_segments", own="owner = :o AND ")
# Without DBA_SEGMENTS: only works when the connected user owns the table.
SEGMENTS_USER = _SEG.format(segs="user_segments", own="USER = :o AND ")


# ---- init parameters that change performance, by group, compared EF vs HD -----------------------
PARAMETER_GROUPS: dict[str, tuple[str, ...]] = {
    "Memory": ("sga_max_size", "sga_target", "memory_target", "memory_max_target", "db_cache_size",
               "shared_pool_size", "large_pool_size", "inmemory_size", "pga_aggregate_target",
               "pga_aggregate_limit", "use_large_pages", "db_big_table_cache_percent_target"),
    "CPU and processes": ("cpu_count", "cpu_min_count", "resource_manager_plan", "processes", "sessions",
                          "db_writer_processes", "dbwr_io_slaves", "session_cached_cursors", "open_cursors"),
    "Parallel query": ("parallel_max_servers", "parallel_min_servers", "parallel_servers_target",
                       "parallel_degree_policy", "parallel_degree_limit", "parallel_threads_per_cpu",
                       "parallel_force_local", "parallel_min_time_threshold", "parallel_adaptive_multi_user"),
    "Optimizer": ("optimizer_features_enable", "optimizer_mode", "optimizer_index_cost_adj",
                  "optimizer_index_caching", "optimizer_adaptive_plans", "optimizer_adaptive_statistics",
                  "optimizer_dynamic_sampling", "cursor_sharing", "result_cache_mode", "statistics_level",
                  "compatible"),
    "I/O and Exadata": ("db_block_size", "db_file_multiblock_read_count", "cell_offload_processing",
                        "cell_offload_plan_display", "filesystemio_options", "disk_asynch_io",
                        "db_keep_cache_size", "db_recycle_cache_size", "_serial_direct_read"),
}
PARAMETER_NAMES: tuple[str, ...] = tuple(n for g in PARAMETER_GROUPS.values() for n in g)
# Constant names only (no user input), so a literal IN list is safe. Hidden parameters show only when set.
PARAMETERS = ("SELECT name, value, display_value, isdefault FROM v$parameter WHERE name IN ("
              + ", ".join(f"'{n}'" for n in PARAMETER_NAMES) + ") ORDER BY name")
