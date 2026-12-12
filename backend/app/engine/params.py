"""Init parameters, EF vs HD: same, close (sizes and counts within 10%) or different."""
from __future__ import annotations

from typing import Any, Iterable

from ..oracle.sql import PARAMETER_GROUPS, PARAMETER_NAMES

CLOSE = 1.10          # numbers within 10% of each other count as "close"

GROUP_OF = {n: g for g, names in PARAMETER_GROUPS.items() for n in names}

# Why a difference matters for an EF vs HD comparison (shown next to the parameter).
NOTES = {
    "sga_max_size": "Buffer cache headroom: more cache means fewer physical reads.",
    "sga_target": "Buffer cache headroom: more cache means fewer physical reads.",
    "db_cache_size": "A fixed minimum buffer cache; changes how much data stays cached.",
    "memory_target": "Automatic memory management moves memory between SGA and PGA.",
    "pga_aggregate_target": "Sort and hash work areas: too small spills to temp.",
    "pga_aggregate_limit": "Hard PGA limit: big parallel sorts can fail or spill.",
    "inmemory_size": "Column store: queries may not read storage at all.",
    "db_big_table_cache_percent_target": "Caches large scans in the buffer cache instead of direct reads.",
    "use_large_pages": "HugePages for the SGA; affects CPU and memory overhead.",
    "cpu_count": "CPU available to the instance (also caps parallelism and Resource Manager).",
    "cpu_min_count": "CPU guaranteed under instance caging.",
    "resource_manager_plan": "A plan can throttle CPU or parallel statements.",
    "db_writer_processes": "Write throughput for dirty buffers: matters for loads and checkpoints.",
    "processes": "Session ceiling; rarely affects one query.",
    "parallel_max_servers": "Upper limit of parallel slaves: a query may get fewer than its DOP.",
    "parallel_servers_target": "Above this, parallel statements queue or downgrade.",
    "parallel_degree_policy": "AUTO lets the optimizer pick the DOP: plans and DOP can differ.",
    "parallel_degree_limit": "Caps automatic DOP.",
    "parallel_force_local": "Keeps slaves on one RAC instance.",
    "parallel_threads_per_cpu": "Feeds the default DOP.",
    "optimizer_features_enable": "Different optimizer behaviour: plans can differ.",
    "optimizer_mode": "ALL_ROWS vs FIRST_ROWS changes plans.",
    "optimizer_index_cost_adj": "Bias for or against index access: plans can differ.",
    "optimizer_index_caching": "Bias for nested loops with cached indexes.",
    "optimizer_adaptive_plans": "Plans can switch at run time.",
    "optimizer_adaptive_statistics": "Dynamic statistics and SQL plan directives.",
    "optimizer_dynamic_sampling": "Sampling level at parse time.",
    "cursor_sharing": "FORCE replaces literals with binds: plans can differ.",
    "result_cache_mode": "FORCE may answer queries from the result cache.",
    "statistics_level": "ALL adds row-source timing overhead and gives exact plan statistics.",
    "compatible": "Feature level of the database.",
    "db_block_size": "Block size changes I/O sizes and counts.",
    "db_file_multiblock_read_count": "Multiblock read size: costing and full-scan I/O size.",
    "cell_offload_processing": "FALSE turns smart scan off.",
    "filesystemio_options": "Asynchronous and direct I/O at the OS level.",
    "disk_asynch_io": "Asynchronous I/O.",
    "_serial_direct_read": "Forces or prevents direct path reads (and so smart scan) for serial scans.",
    "db_keep_cache_size": "KEEP pool for segments marked BUFFER_POOL KEEP.",
}


def _num(v: str | None) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def status(a: dict | None, b: dict | None) -> str:
    if a is None or b is None:
        return "missing"
    va, vb = (a.get("value") or "").strip(), (b.get("value") or "").strip()
    if va.upper() == vb.upper():
        return "same"
    na, nb = _num(va), _num(vb)
    if na is not None and nb is not None and na > 0 and nb > 0 and max(na, nb) / min(na, nb) <= CLOSE:
        return "close"
    return "differs"


def _by_name(params: Iterable[Any] | None) -> dict[str, dict] | None:
    if params is None:
        return None
    out = {}
    for p in params:
        d = p if isinstance(p, dict) else p.model_dump()
        out[d["name"]] = d
    return out


def compare(ef: Iterable[Any] | None, hd: Iterable[Any] | None) -> dict[str, Any]:
    """Rows in group order; ef/hd None means that side was not read."""
    a, b = _by_name(ef), _by_name(hd)
    rows = []
    for name in PARAMETER_NAMES:
        pa, pb = (a or {}).get(name), (b or {}).get(name)
        if pa is None and pb is None:
            continue
        rows.append({"name": name, "group": GROUP_OF[name], "note": NOTES.get(name, ""),
                     "ef": pa, "hd": pb, "status": status(pa, pb) if a is not None and b is not None else "missing"})
    counts = {s: sum(r["status"] == s for r in rows) for s in ("same", "close", "differs", "missing")}
    return {"rows": rows, "counts": counts, "groups": list(PARAMETER_GROUPS)}


def differences(pa: dict[str, dict] | None, pb: dict[str, dict] | None) -> list[tuple[str, str, str]]:
    """(name, value A, value B) for every parameter that differs (not merely close), in group order."""
    if not pa or not pb:
        return []
    out = []
    for name in PARAMETER_NAMES:
        x, y = pa.get(name), pb.get(name)
        if x is not None and y is not None and status(x, y) == "differs":
            out.append((name, x.get("display") or x.get("value") or "(not set)",
                        y.get("display") or y.get("value") or "(not set)"))
    return out


def snapshot(params: Iterable[Any]) -> dict[str, dict]:
    """What a run stores per side: name -> {value, display, is_default}."""
    return {k: {kk: vv for kk, vv in v.items() if kk != "name"} for k, v in (_by_name(params) or {}).items()}
