"""History: run list rows with per-side medians, the per-query trend, and CSV / zip export."""
from __future__ import annotations

import csv
import io
import json
import zipfile
from typing import Any, Iterable

from ..db import Database
from ..oracle.source import TARGETS
from ..redact import REDACTOR
from . import stats
from .runner import summary

SIDE_FIELDS = ("db_name", "version", "rac_instances", "cells", "cell_model", "cell_version")


def _sides(elapsed: dict[str, list[float]], phv: dict[str, list[int]]) -> dict[str, Any]:
    out = {}
    for t in TARGETS:
        s = stats.summarise(elapsed.get(t, [])) or {}
        out[t] = {"n": s.get("n", 0), "median_ms": s.get("median"), "min_ms": s.get("min"), "max_ms": s.get("max"),
                  "spread_pct": s.get("spread_pct"), "plan_hash_values": phv.get(t, [])}
    return out


def diff_pct(a: float | None, b: float | None) -> float | None:
    """How much slower (positive) or faster (negative) b is than a, in %."""
    if a is None or b is None or a <= 0:
        return None
    return round((b - a) / a * 100, 1)


def with_medians(db: Database, runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ids = [r["id"] for r in runs]
    elapsed, phv = db.measured_elapsed(ids), db.plan_hashes(ids)
    out = []
    for r in runs:
        sides = _sides(elapsed.get(r["id"], {}), phv.get(r["id"], {}))
        out.append({**r, "sides": sides, "hd_vs_ef_pct": diff_pct(sides["ef"]["median_ms"], sides["hd"]["median_ms"])})
    return out


def trend(db: Database, query_id: int) -> dict[str, Any] | None:
    q = db.get_query(query_id)
    if q is None:
        return None
    runs = list(reversed(db.list_runs(10_000, query_id=query_id)))      # oldest first
    points = []
    for r in with_medians(db, runs):
        if not any(r["sides"][t]["n"] for t in TARGETS):
            continue
        points.append({
            "run_id": r["id"], "created_at": r["created_at"], "label": r["label"], "status": r["status"],
            "demo": r["demo"], "sides": r["sides"], "hd_vs_ef_pct": r["hd_vs_ef_pct"],
            "systems": {t: {k: (r["targets"].get(t) or {}).get(k) for k in SIDE_FIELDS} for t in TARGETS},
        })
    return {"query": q, "points": points}


# ---- export ----------------------------------------------------------------------------------
ITER_COLS = ["run_id", "seq", "target", "warmup", "status", "elapsed_ms", "rows", "sql_id", "child_number",
             "plan_hash_value", "started_at", "error"]


def _csv(header: list[str], rows: Iterable[Iterable[Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for row in rows:
        w.writerow(["" if v is None else v for v in row])
    return REDACTOR.text(buf.getvalue())


def _iter_row(run_id: int, i: dict[str, Any]) -> list[Any]:
    return [run_id if c == "run_id" else (int(i[c]) if c == "warmup" else i.get(c)) for c in ITER_COLS]


def run_csv(db: Database, run_id: int) -> str:
    """One CSV per run, long format: every iteration's attributes, then one row per measured value."""
    its = db.iterations(run_id)
    values = db.iteration_values(run_id)

    def rows():
        for i in its:
            base = _iter_row(run_id, i)
            vals = values.get(i["id"], {})
            if not vals:
                yield base + ["", "", ""]
            for kind in sorted(vals):
                for name, v in sorted(vals[kind].items()):
                    yield base + [kind, name, v]
    return _csv(ITER_COLS + ["kind", "name", "value"], rows())


def run_files(db: Database, run_id: int) -> dict[str, str]:
    """The files of one run in an export zip."""
    run = db.get_run(run_id)
    if run is None:
        return {}
    its = db.iterations(run_id)
    cal = db.iteration_values(run_id, "calibrations")
    meta = {k: v for k, v in run.items() if k not in ("sql_text",)}
    meta["summary"] = {t: {"iterations": s["iterations"], "elapsed_ms": s["elapsed_ms"],
                           "plan_hash_values": s["plan_hash_values"]} for t, s in summary(db, run_id).items()}
    files = {
        "run.json": REDACTOR.text(json.dumps(meta, indent=2, default=str)),
        "query.sql": REDACTOR.text(run["sql_text"].rstrip() + "\n"),
        "iterations.csv": _csv(ITER_COLS, (_iter_row(run_id, i) for i in its)),
        "values.csv": run_csv(db, run_id),
        "calibration.csv": _csv(["run_id", "seq", "target", "kind", "name", "value"],
                                ([run_id, i["seq"], i["target"], k, n, v]
                                 for i in its for k, names in sorted(cal.get(i["id"], {}).items())
                                 for n, v in sorted(names.items()))),
    }
    for p in db.plans(run_id):
        files[f"plans/{p['target']}_{p['plan_hash_value']}.txt"] = REDACTOR.text(p["plan_text"])
    return files


def zip_runs(db: Database, run_ids: list[int]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        found = []
        for rid in run_ids:
            files = run_files(db, rid)
            if not files:
                continue
            found.append(rid)
            for name, text in files.items():
                z.writestr(f"run_{rid}/{name}", text)
        z.writestr("README.txt", "ExaCompare export: one folder per run.\n"
                   "  run.json         parameters, both systems as probed at run time, elapsed summary per side\n"
                   "  query.sql        the SQL text\n"
                   "  iterations.csv   one row per iteration (warm-ups included, warmup=1)\n"
                   "  values.csv       long format: every statistic, time model, wait and V$SQL delta\n"
                   "  calibration.csv  the measured cost of the snapshot query, subtracted from every delta\n"
                   "  plans/           DBMS_XPLAN.DISPLAY_CURSOR output per side and plan hash value\n"
                   f"Runs: {', '.join(map(str, found)) or 'none'}\n")
    return buf.getvalue()
