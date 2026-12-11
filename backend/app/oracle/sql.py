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
