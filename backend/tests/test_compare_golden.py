"""Golden tests for the comparison maths and the findings. Regenerate only after checking by hand:
    EXACMP_REGEN=1 pytest tests/test_compare_golden.py
"""
import json
import os
from pathlib import Path

import pytest

from app.engine import stats
from app.engine.compare import compare_sides

GOLDEN = Path(__file__).parent / "golden"
CASES = json.loads((GOLDEN / "compare_input.json").read_text())["cases"]


def _side(spec, name):
    values = {k: {n: stats.summarise([v]) for n, v in names.items()} for k, names in spec["values"].items()}
    return {"name": name, "elapsed_series": spec["elapsed"],
            "side": {"iterations": len(spec["elapsed"]), "elapsed_ms": stats.summarise(spec["elapsed"]),
                     "plan_hash_values": spec["phv"], "values": values}}


def compute(case):
    c = CASES[case]
    out = compare_sides(_side(c["a"], "EF"), _side(c["b"], "HD"))
    return json.loads(json.dumps(out, sort_keys=True))


def test_golden():
    got = {case: compute(case) for case in CASES}
    path = GOLDEN / "compare_expected.json"
    if os.environ.get("EXACMP_REGEN") == "1":
        path.write_text(json.dumps(got, indent=1, sort_keys=True) + "\n")
    assert got == json.loads(path.read_text())


def rules(case):
    return [f["rule"] for f in compute(case)["findings"]]


def test_index_latency_case():
    r = compute("index_latency")
    m = r["metrics"]
    assert m["a"]["single_block_ms"] == pytest.approx(0.22)
    assert m["b"]["single_block_ms"] == pytest.approx(18998 / 3310, rel=1e-6)
    assert m["a"]["flash_hit_pct"] == pytest.approx(3280 / 3300 * 100)
    assert rules("index_latency")[:2] == ["speed", "single_block_latency"]
    assert r["findings"][0]["title"] == "HD is 22.7× slower than EF"
    k = {x["key"]: x for x in r["kpis"]}
    assert k["elapsed_ms"]["diff_pct"] == pytest.approx((19100 - 840) / 840 * 100)


def test_no_smart_scan_case():
    r = compute("no_smart_scan_on_hd")
    assert "no_smart_scan" in rules("no_smart_scan_on_hd")
    m = r["metrics"]["a"]
    assert m["offload_efficiency_pct"] == pytest.approx((1 - 496186953 / 9966403584) * 100)
    assert r["metrics"]["b"]["multiblock_ms"] == pytest.approx(5980 / 9600)
    assert "storage_index" not in rules("no_smart_scan_on_hd")    # implied by the missing smart scan


def test_plan_differs_case():
    r = compute("plan_differs")
    assert r["plan_hash_differs"] is True
    got = rules("plan_differs")
    assert "plan_differs" in got and "different_work" in got and "cpu_bound" in got


def test_time_breakdown_sums_to_elapsed():
    r = compute("index_latency")
    tb = r["time_breakdown"]["b"]
    assert sum(tb.values()) == pytest.approx(19050 + 2.7, rel=1e-9)
