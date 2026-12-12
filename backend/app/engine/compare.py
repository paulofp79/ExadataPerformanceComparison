"""Side-by-side comparison of two measured sides (by default one run's EF vs HD).

Everything here works on the per-side summaries from runner.summary(): medians across the measured
iterations. Golden-tested in tests/test_compare_golden.py.
"""
from __future__ import annotations

from typing import Any

from ..db import Database
from . import findings
from .runner import summary

# Wait events by I/O type. Newer releases split some events (': flash cache', ': RDMA', ': pmem cache', ...).
SINGLE_BLOCK = ("cell single block physical read", "db file sequential read")
MULTI_BLOCK = ("cell multiblock physical read", "db file scattered read", "cell list of blocks physical read",
               "db file parallel read")
SMART_SCAN = ("cell smart table scan", "cell smart index scan", "cell external table smart scan")
CLIENT_EVENT = "SQL*Net message from client"


def _med(side: dict, kind: str, name: str) -> float:
    v = side["values"].get(kind, {}).get(name)
    return float(v["median"]) if v else 0.0


def _sum_events(side: dict, kind: str, prefixes: tuple[str, ...]) -> float:
    return sum(float(v["median"]) for n, v in side["values"].get(kind, {}).items()
               if any(n == p or n.startswith(p + ":") for p in prefixes))


def _avg_ms(side: dict, prefixes: tuple[str, ...]) -> float | None:
    waits = _sum_events(side, "event_waits", prefixes)
    return (_sum_events(side, "event_us", prefixes) / waits / 1000.0) if waits else None


def metrics(side: dict) -> dict[str, float | None]:
    """The numbers the KPI tiles, charts and findings use, for one side."""
    el = side.get("elapsed_ms") or {}
    sqlio = side["values"].get("sqlio", {})
    eligible = _med(side, "stat", "cell physical IO bytes eligible for predicate offload") or \
        (float(sqlio["io_cell_offload_eligible_bytes"]["median"]) if "io_cell_offload_eligible_bytes" in sqlio else 0.0)
    returned = _med(side, "stat", "cell physical IO interconnect bytes returned by smart scan") or \
        (float(sqlio["io_cell_offload_returned_bytes"]["median"]) if "io_cell_offload_returned_bytes" in sqlio else 0.0)
    interconnect = float(sqlio["io_interconnect_bytes"]["median"]) if "io_interconnect_bytes" in sqlio else \
        _med(side, "stat", "cell physical IO interconnect bytes")
    read_reqs = _med(side, "stat", "physical read total IO requests")
    hits = _med(side, "stat", "cell flash cache read hits")
    db_time_ms = _med(side, "time", "DB time") / 1000.0
    cpu_ms = _med(side, "time", "DB CPU") / 1000.0
    return {
        "elapsed_ms": el.get("median"), "elapsed_min_ms": el.get("min"), "elapsed_max_ms": el.get("max"),
        "elapsed_spread_pct": el.get("spread_pct"),
        "db_time_ms": db_time_ms, "cpu_ms": cpu_ms,
        "wait_ms": max(0.0, db_time_ms - cpu_ms),
        "client_ms": _sum_events(side, "event_us", (CLIENT_EVENT,)) / 1000.0,
        "parse_ms": _med(side, "time", "parse time elapsed") / 1000.0,
        "consistent_gets": _med(side, "stat", "consistent gets"),
        "logical_reads": _med(side, "stat", "session logical reads"),
        "physical_reads": _med(side, "stat", "physical reads"),
        "physical_read_bytes": _med(side, "stat", "physical read total bytes") or
        (float(sqlio["physical_read_bytes"]["median"]) if "physical_read_bytes" in sqlio else 0.0),
        "read_requests": read_reqs,
        "offload_eligible_bytes": eligible,
        "smart_scan_returned_bytes": returned,
        "interconnect_bytes": interconnect,
        "offload_efficiency_pct": ((1 - returned / eligible) * 100.0) if eligible else None,
        "storage_index_saved_bytes": _med(side, "stat", "cell physical IO bytes saved by storage index"),
        "flash_hit_pct": (min(100.0, hits / read_reqs * 100.0) if read_reqs else None),
        "single_block_reads": _sum_events(side, "event_waits", SINGLE_BLOCK),
        "single_block_ms": _avg_ms(side, SINGLE_BLOCK),
        "multiblock_reads": _sum_events(side, "event_waits", MULTI_BLOCK),
        "multiblock_ms": _avg_ms(side, MULTI_BLOCK),
        "smart_scan_waits": _sum_events(side, "event_waits", SMART_SCAN),
        "smart_scan_wait_ms": _sum_events(side, "event_us", SMART_SCAN) / 1000.0,
        "smart_scan_avg_ms": _avg_ms(side, SMART_SCAN),
        "hard_parses": _med(side, "stat", "parse count (hard)"),
    }


# (key, label, unit, which direction is better)
KPIS: list[tuple[str, str, str, str]] = [
    ("elapsed_ms", "Elapsed (median)", "ms", "lower"),
    ("cpu_ms", "DB CPU", "ms", "lower"),
    ("wait_ms", "DB wait time", "ms", "lower"),
    ("consistent_gets", "Consistent gets", "count", "lower"),
    ("physical_reads", "Physical reads", "count", "lower"),
    ("physical_read_bytes", "Physical read bytes", "bytes", "lower"),
    ("offload_eligible_bytes", "Offload eligible", "bytes", "neutral"),
    ("interconnect_bytes", "Interconnect bytes", "bytes", "lower"),
    ("offload_efficiency_pct", "Offload efficiency", "pct", "higher"),
    ("storage_index_saved_bytes", "Saved by storage index", "bytes", "higher"),
    ("flash_hit_pct", "Flash cache hit", "pct", "higher"),
    ("single_block_ms", "Single-block read", "ms", "lower"),
    ("multiblock_ms", "Multiblock read", "ms", "lower"),
    ("smart_scan_avg_ms", "Smart scan wait (avg)", "ms", "lower"),
]


def diff_pct(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or a == 0:
        return None
    return (b - a) / a * 100.0


def _top_events(side: dict, n: int = 8) -> dict[str, float]:
    ev = {k: float(v["median"]) / 1000.0 for k, v in side["values"].get("event_us", {}).items() if k != CLIENT_EVENT}
    return dict(sorted(ev.items(), key=lambda kv: -kv[1])[:n])


def compare_sides(a: dict, b: dict) -> dict[str, Any]:
    """a, b: {"side": summary-of-one-side, "label": str, ...}. Returns KPIs, chart data and findings."""
    ma, mb = metrics(a["side"]), metrics(b["side"])
    kpis = [{"key": k, "label": label, "unit": unit, "better": better, "a": ma[k], "b": mb[k],
             "diff_pct": diff_pct(ma[k], mb[k])} for k, label, unit, better in KPIS]
    events = sorted(set(_top_events(a["side"])) | set(_top_events(b["side"])),
                    key=lambda e: -max(_top_events(a["side"]).get(e, 0), _top_events(b["side"]).get(e, 0)))
    ev_a, ev_b = a["side"]["values"].get("event_us", {}), b["side"]["values"].get("event_us", {})
    phv_a, phv_b = a["side"]["plan_hash_values"], b["side"]["plan_hash_values"]
    return {
        "metrics": {"a": ma, "b": mb},
        "kpis": kpis,
        "elapsed": {"a": a.get("elapsed_series", []), "b": b.get("elapsed_series", [])},
        "time_breakdown": {s: {"DB CPU": m["cpu_ms"], "DB waits": m["wait_ms"], "Client / network": m["client_ms"]}
                           for s, m in (("a", ma), ("b", mb))},
        "wait_events": {"events": events[:8],
                        "a": [float(ev_a[e]["median"]) / 1000.0 if e in ev_a else 0.0 for e in events[:8]],
                        "b": [float(ev_b[e]["median"]) / 1000.0 if e in ev_b else 0.0 for e in events[:8]]},
        "plan_hash_values": {"a": phv_a, "b": phv_b},
        "plan_hash_differs": bool(phv_a and phv_b and set(phv_a) != set(phv_b)) or len(phv_a) > 1 or len(phv_b) > 1,
        "findings": findings.evaluate(ma, mb, a["name"], b["name"], phv_a, phv_b,
                                      (a.get("info") or {}).get("parameters"), (b.get("info") or {}).get("parameters")),
    }


def side_of_run(db: Database, run_id: int, target: str) -> dict[str, Any] | None:
    run = db.get_run(run_id)
    if run is None:
        return None
    summ = summary(db, run_id)[target]
    its = [i for i in db.iterations(run_id) if i["target"] == target and i["status"] == "ok" and not i["warmup"]]
    plans = [p for p in db.plans(run_id) if p["target"] == target]
    return {"run_id": run_id, "target": target, "name": target.upper(), "side": summ,
            "elapsed_series": [i["elapsed_ms"] for i in its], "label": run["label"], "sql_text": run["sql_text"],
            "sql_hash": run["sql_hash"], "created_at": run["created_at"], "demo": run["demo"],
            "info": run["targets"].get(target), "plans": plans}


def compare(db: Database, a: tuple[int, str], b: tuple[int, str]) -> dict[str, Any] | None:
    sa, sb = side_of_run(db, *a), side_of_run(db, *b)
    if sa is None or sb is None:
        return None
    if a[1] == b[1]:     # same side twice (two runs on EF, say): name them by run
        sa["name"], sb["name"] = f"{a[1].upper()} run {a[0]}", f"{b[1].upper()} run {b[0]}"
    result = compare_sides(sa, sb)
    meta = ("run_id", "target", "name", "label", "sql_text", "sql_hash", "created_at", "demo", "info", "plans")
    result["a"] = {k: sa[k] for k in meta} | {"iterations": sa["side"]["iterations"]}
    result["b"] = {k: sb[k] for k in meta} | {"iterations": sb["side"]["iterations"]}
    result["same_sql"] = sa["sql_hash"] == sb["sql_hash"]
    return result


def stat_rows(db: Database, a: tuple[int, str], b: tuple[int, str]) -> list[dict[str, Any]]:
    """Every delta of both sides: kind, name, median/min/max per side and the % difference."""
    sa, sb = side_of_run(db, *a), side_of_run(db, *b)
    if sa is None or sb is None:
        return []
    va, vb = sa["side"]["values"], sb["side"]["values"]
    rows = []
    for kind in sorted(set(va) | set(vb)):
        for name in sorted(set(va.get(kind, {})) | set(vb.get(kind, {}))):
            x, y = va.get(kind, {}).get(name), vb.get(kind, {}).get(name)
            rows.append({"kind": kind, "name": name,
                         "a_median": x["median"] if x else 0.0, "a_min": x["min"] if x else 0.0,
                         "a_max": x["max"] if x else 0.0,
                         "b_median": y["median"] if y else 0.0, "b_min": y["min"] if y else 0.0,
                         "b_max": y["max"] if y else 0.0,
                         "diff_pct": diff_pct(x["median"] if x else 0.0, y["median"] if y else 0.0)})
    return rows
