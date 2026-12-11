"""Session statistic deltas with the snapshot cost subtracted, and their spread across iterations.

A snapshot is {kind: {name: value}} with kind in KINDS. Missing names count as 0.
"""
from __future__ import annotations

from statistics import median
from typing import Iterable

Snapshot = dict[str, dict[str, float]]
KINDS = ("stat", "time", "event_waits", "event_us")


def diff(a: Snapshot, b: Snapshot) -> Snapshot:
    """b - a for every name in either snapshot."""
    out: Snapshot = {}
    for k in KINDS:
        av, bv = a.get(k, {}), b.get(k, {})
        out[k] = {n: float(bv.get(n, 0)) - float(av.get(n, 0)) for n in set(av) | set(bv)}
    return out


def calibration(snaps: list[Snapshot]) -> Snapshot:
    """What one snapshot query costs in this session: the median delta between consecutive snapshots.

    Needs at least two snapshots. Negative medians (counter noise) are treated as 0.
    """
    if len(snaps) < 2:
        return {k: {} for k in KINDS}
    deltas = [diff(a, b) for a, b in zip(snaps, snaps[1:])]
    out: Snapshot = {}
    for k in KINDS:
        names = set().union(*(d[k] for d in deltas))
        out[k] = {}
        for n in names:
            m = median(d[k].get(n, 0.0) for d in deltas)
            if m > 0:
                out[k][n] = m
    return out


def measured(before: Snapshot, after: Snapshot, calib: Snapshot) -> Snapshot:
    """after - before - calib, floored at 0 (cumulative counters cannot go down); zeros dropped."""
    d = diff(before, after)
    out: Snapshot = {}
    for k in KINDS:
        out[k] = {}
        for n, v in d[k].items():
            v -= calib.get(k, {}).get(n, 0.0)
            if v > 0:
                out[k][n] = round(v, 6)
    return out


def summarise(values: Iterable[float]) -> dict[str, float] | None:
    vals = sorted(values)
    if not vals:
        return None
    med = median(vals)
    return {"median": med, "min": vals[0], "max": vals[-1], "mean": sum(vals) / len(vals), "n": len(vals),
            "spread_pct": ((vals[-1] - vals[0]) / med * 100.0) if med else 0.0}


def aggregate(deltas: list[Snapshot]) -> dict[str, dict[str, dict[str, float]]]:
    """Per kind and name: median/min/max/mean across iterations. An iteration without the name counts as 0."""
    out: dict[str, dict[str, dict[str, float]]] = {}
    kinds = list(KINDS) + sorted({k for d in deltas for k in d} - set(KINDS))   # e.g. 'sqlio'
    for k in kinds:
        names = set().union(*(d.get(k, {}) for d in deltas)) if deltas else set()
        out[k] = {n: summarise(d.get(k, {}).get(n, 0.0) for d in deltas) for n in sorted(names)}  # type: ignore[misc]
    return out
