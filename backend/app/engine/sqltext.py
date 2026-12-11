"""Preparing the user's SQL for a measured iteration: clean it, tag it, optionally wrap it or add a hint."""
from __future__ import annotations

import hashlib
import re

_HINT = re.compile(r"^(\s*(?:SELECT|WITH|INSERT|UPDATE|DELETE|MERGE)\b)(\s*/\*\+)?", re.I)
_LEAD = re.compile(r"^\s*(SELECT|WITH)\b", re.I)


def clean(sql: str) -> str:
    """Strip whitespace, a trailing ';' and a SQL*Plus '/' line."""
    s = sql.strip()
    s = re.sub(r"\n\s*/\s*$", "", s).rstrip()
    while s.endswith(";"):
        s = s[:-1].rstrip()
    return s


def is_query(sql: str) -> bool:
    return bool(_LEAD.match(clean(sql)))


def tag(run_id: int, seq: int) -> str:
    return f"EXACMP:{run_id}:{seq}"


def prepare(sql: str, run_id: int, seq: int, *, count_only: bool = False, gather_stats: bool = False) -> str:
    """The statement actually sent: '/* EXACMP:<run>:<iter> */' first so V$SQL finds it, the user's SQL
    either as is or wrapped in SELECT COUNT(*), and GATHER_PLAN_STATISTICS merged into an existing hint."""
    s = clean(sql)
    if count_only:
        s = f"SELECT COUNT(*) FROM (\n{s}\n)"
    if gather_stats:
        m = _HINT.match(s)
        if m and m.group(2):            # existing hint comment: add ours inside it (only the first one counts)
            s = s[:m.end()] + " GATHER_PLAN_STATISTICS" + s[m.end():]
        elif m:
            s = s[:m.end(1)] + " /*+ GATHER_PLAN_STATISTICS */" + s[m.end(1):]
    return f"/* {tag(run_id, seq)} */ {s}"


def normalise(sql: str) -> str:
    """For grouping runs of the same query: whitespace collapsed, case kept inside literals."""
    return re.sub(r"\s+", " ", clean(sql)).strip()


def sql_hash(sql: str) -> str:
    return hashlib.sha1(normalise(sql).encode()).hexdigest()[:16]
