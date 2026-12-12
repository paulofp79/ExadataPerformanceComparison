"""Rule-based findings: why one side is slower, in words, with the numbers that triggered each rule.

Input: the metrics() of side A and side B (by default A = EF, B = HD). Each finding has a severity
('headline' | 'key' | 'warn' | 'info'), a one-line title and a detail sentence. 'headline' says which side is
slower and by how much; 'key' findings explain why.
"""
from __future__ import annotations

from typing import Any

from .params import differences


def _ms(v: float | None) -> str:
    if v is None:
        return "?"
    return f"{v:.2f} ms" if v < 10 else f"{v:,.0f} ms"


def _n(v: float | None) -> str:
    return "?" if v is None else f"{v:,.0f}"


def _gb(v: float | None) -> str:
    return "?" if v is None else f"{v / 1024 ** 3:,.2f} GB"


def _ratio(a: float | None, b: float | None) -> float | None:
    if not a or b is None:
        return None
    return b / a


def evaluate(a: dict[str, Any], b: dict[str, Any], name_a: str = "EF", name_b: str = "HD",
             phv_a: list[int] | None = None, phv_b: list[int] | None = None,
             params_a: dict[str, dict] | None = None, params_b: dict[str, dict] | None = None) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []

    def add(sev: str, rule: str, title: str, detail: str) -> None:
        out.append({"severity": sev, "rule": rule, "title": title, "detail": detail})

    ea, eb = a.get("elapsed_ms"), b.get("elapsed_ms")
    if ea is None or eb is None:
        add("warn", "no_data", "Not enough measured iterations",
            f"{name_a if ea is None else name_b} has no successful measured iteration to compare.")
        return out

    # who is slower, by how much
    slow, fast, ns, nf = (b, a, name_b, name_a) if eb >= ea else (a, b, name_a, name_b)
    r = max(ea, eb) / min(ea, eb) if min(ea, eb) > 0 else None
    if r is None or r < 1.05:
        add("headline", "same_speed", f"{name_a} and {name_b} take about the same time",
            f"Median elapsed {_ms(ea)} vs {_ms(eb)}: less than 5% apart.")
    else:
        add("headline", "speed", f"{ns} is {r:.1f}× slower than {nf}",
            f"Median elapsed {_ms(slow['elapsed_ms'])} on {ns} vs {_ms(fast['elapsed_ms'])} on {nf}.")

    # different plans make every other comparison about the plan, not the storage
    if phv_a and phv_b and set(phv_a) != set(phv_b):
        add("warn", "plan_differs", "The execution plans differ",
            f"Plan hash value {', '.join(map(str, phv_a))} on {name_a} vs {', '.join(map(str, phv_b))} on {name_b}. "
            "Differences below may come from the plan, not the storage.")
    # init parameters recorded at run time
    diffs = differences(params_a, params_b)
    if diffs:
        shown = "; ".join(f"{n} {x} vs {y}" for n, x, y in diffs[:6])
        more = f" and {len(diffs) - 6} more" if len(diffs) > 6 else ""
        add("warn", "params_differ", f"{len(diffs)} performance parameter{'s' if len(diffs) > 1 else ''} differ",
            f"{name_a} vs {name_b}: {shown}{more}. Part of the difference may come from the configuration, "
            "not the storage.")
    for nm, phv in ((name_a, phv_a), (name_b, phv_b)):
        if phv and len(phv) > 1:
            add("warn", "plan_changed", f"The plan changed between iterations on {nm}",
                f"Plan hash values seen: {', '.join(map(str, phv))}.")

    # smart scan on one side only
    for x, y, nx, ny in ((a, b, name_a, name_b), (b, a, name_b, name_a)):
        if (x.get("offload_eligible_bytes") or 0) > 0 and not (y.get("offload_eligible_bytes") or 0):
            add("key", "no_smart_scan", f"Smart scan did not happen on {ny}",
                f"{nx} offloaded {_gb(x['offload_eligible_bytes'])}; {ny} offloaded nothing. Check whether {ny} "
                "used buffered reads instead of direct path reads (table size vs _small_table_threshold, "
                "buffer cache size, cell_offload_processing, a different plan).")

    if r is not None and r >= 1.05:
        # same single-block I/O, different latency
        sb_s, sb_f = slow.get("single_block_ms"), fast.get("single_block_ms")
        n_s, n_f = slow.get("single_block_reads") or 0, fast.get("single_block_reads") or 0
        sb_time_s = (sb_s or 0) * n_s
        if sb_s and sb_f and sb_s / sb_f >= 2 and sb_time_s >= 0.3 * slow["elapsed_ms"]:
            ratio_n = _ratio(n_f, n_s)
            if ratio_n is not None and 0.75 <= ratio_n <= 1.33:
                add("key", "single_block_latency",
                    f"{ns} is slower because of cell single block physical read latency, not more I/O",
                    f"About the same number of single-block reads ({_n(n_s)} vs {_n(n_f)}), but each one takes "
                    f"{_ms(sb_s)} on {ns} vs {_ms(sb_f)} on {nf}. That is {_ms(sb_time_s)} of the "
                    f"{_ms(slow['elapsed_ms'])} on {ns}.")
            else:
                add("key", "single_block_latency_and_count",
                    f"{ns} waits longer on single-block reads: slower reads and a different count",
                    f"{_n(n_s)} single-block reads at {_ms(sb_s)} on {ns} vs {_n(n_f)} at {_ms(sb_f)} on {nf}.")

        # smart scan on both, slower scan
        ss_s, ss_f = slow.get("smart_scan_wait_ms") or 0, fast.get("smart_scan_wait_ms") or 0
        el_s, el_f = slow.get("offload_eligible_bytes") or 0, fast.get("offload_eligible_bytes") or 0
        if ss_s and ss_f and ss_s >= 0.3 * slow["elapsed_ms"] and ss_s / ss_f >= 1.5 \
                and el_f and 0.9 <= el_s / el_f <= 1.1:
            add("key", "smart_scan_throughput", f"{ns} scans the same data more slowly",
                f"Both offloaded {_gb(el_s)}, but smart scan waits took {_ms(ss_s)} on {ns} vs {_ms(ss_f)} on "
                f"{nf} ({el_s / 1024 ** 2 / (ss_s / 1000):,.0f} vs {el_f / 1024 ** 2 / (ss_f / 1000):,.0f} MB/s): "
                "the storage delivers the scan more slowly (disks vs flash).")

        # more physical I/O
        pr_s, pr_f = slow.get("physical_reads") or 0, fast.get("physical_reads") or 0
        if pr_f and pr_s / pr_f >= 1.5:
            add("key", "more_physical_reads", f"{ns} reads {pr_s / pr_f:.1f}× more blocks from storage",
                f"{_n(pr_s)} physical reads on {ns} vs {_n(pr_f)} on {nf}: less was found in the buffer cache "
                "(cache size, a flush, or a cold start).")

        # CPU bound
        cpu_s = slow.get("cpu_ms") or 0
        if cpu_s >= 0.6 * slow["elapsed_ms"]:
            add("info", "cpu_bound", f"Most of the time on {ns} is CPU",
                f"DB CPU {_ms(cpu_s)} of {_ms(slow['elapsed_ms'])}: storage does not explain the difference; "
                "compare CPU models, clock speed and logical I/O.")

    # same work?
    cg_a, cg_b = a.get("consistent_gets") or 0, b.get("consistent_gets") or 0
    if cg_a and cg_b and not 0.9 <= cg_b / cg_a <= 1.1:
        add("warn", "different_work", "The two sides do a different amount of work",
            f"Consistent gets {_n(cg_a)} on {name_a} vs {_n(cg_b)} on {name_b}. Check that the tables are the same "
            "size (Setup page) and the plans match.")

    # storage index
    si_a, si_b = a.get("storage_index_saved_bytes") or 0, b.get("storage_index_saved_bytes") or 0
    both_scanned = (a.get("offload_eligible_bytes") or 0) > 0 and (b.get("offload_eligible_bytes") or 0) > 0
    if both_scanned and max(si_a, si_b) > 0 and (min(si_a, si_b) == 0 or max(si_a, si_b) / min(si_a, si_b) >= 1.5):
        more, less = (name_a, name_b) if si_a > si_b else (name_b, name_a)
        add("info", "storage_index", f"Storage indexes saved more on {more}",
            f"{_gb(max(si_a, si_b))} skipped on {more} vs {_gb(min(si_a, si_b))} on {less}. Storage indexes are built "
            "in cell memory as data is read; a fresh cell restart or different data order changes them.")

    # flash cache
    fa, fb = a.get("flash_hit_pct"), b.get("flash_hit_pct")
    if fa is not None and fb is not None and abs(fa - fb) >= 20:
        add("info", "flash_hit", "Flash cache hit ratios differ",
            f"{fa:.0f}% of read requests hit flash on {name_a} vs {fb:.0f}% on {name_b}.")

    # noisy measurements
    for m, nm in ((a, name_a), (b, name_b)):
        sp = m.get("elapsed_spread_pct")
        if sp is not None and sp >= 30:
            add("warn", "noisy", f"Elapsed time on {nm} varies a lot between iterations",
                f"Max is {sp:.0f}% above min relative to the median ({_ms(m['elapsed_min_ms'])} to "
                f"{_ms(m['elapsed_max_ms'])}). Run more iterations or check for other load.")

    order = {"headline": -1, "key": 0, "warn": 1, "info": 2}
    return sorted(out, key=lambda f: order[f["severity"]])
