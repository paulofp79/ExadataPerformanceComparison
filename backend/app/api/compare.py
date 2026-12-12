"""Compare two measured sides: KPIs, chart data, findings, plans, and the full stat-delta table."""
from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Request

from ..engine.compare import compare, stat_rows

router = APIRouter(prefix="/api")
_SIDE = re.compile(r"^(\d+):(ef|hd)$")


def _sides(run: int | None, a: str | None, b: str | None) -> tuple[tuple[int, str], tuple[int, str]]:
    if run is not None and not a and not b:
        return (run, "ef"), (run, "hd")
    pa, pb = _SIDE.match(a or ""), _SIDE.match(b or "")
    if not pa or not pb:
        raise HTTPException(422, "give ?run=<id>, or ?a=<run>:<ef|hd>&b=<run>:<ef|hd>")
    return (int(pa[1]), pa[2]), (int(pb[1]), pb[2])


@router.get("/compare")
def get_compare(request: Request, run: int | None = None, a: str | None = None, b: str | None = None):
    sa, sb = _sides(run, a, b)
    out = compare(request.app.state.db, sa, sb)
    if out is None:
        raise HTTPException(404, "run not found")
    return out


@router.get("/compare/stats")
def get_stats(request: Request, run: int | None = None, a: str | None = None, b: str | None = None,
              name: str | None = None, kind: str | None = None):
    """Stat-delta table. name works like LIKE '%name%' (case-insensitive); kind filters stat/time/event_*/sqlio."""
    sa, sb = _sides(run, a, b)
    rows = stat_rows(request.app.state.db, sa, sb)
    if name:
        needle = name.lower().replace("%", "")
        rows = [r for r in rows if needle in r["name"].lower()]
    if kind:
        rows = [r for r in rows if r["kind"] == kind]
    return {"rows": rows}
