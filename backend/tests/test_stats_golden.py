"""Golden tests for the stat-delta maths. Regenerate only after checking the new numbers by hand:
    EXACMP_REGEN=1 pytest tests/test_stats_golden.py
"""
import json
import os
from pathlib import Path

from app.engine import stats

GOLDEN = Path(__file__).parent / "golden"


def compute():
    inp = json.loads((GOLDEN / "stats_input.json").read_text())
    calib = stats.calibration(inp["calibration"])
    return {
        "calibration": calib,
        "measured": stats.measured(inp["calibration"][-1], inp["after"], calib),
        "aggregate": stats.aggregate(inp["iterations_for_aggregate"]),
    }


def test_stats_golden():
    got = json.loads(json.dumps(compute(), sort_keys=True))
    path = GOLDEN / "stats_expected.json"
    if os.environ.get("EXACMP_REGEN") == "1":
        path.write_text(json.dumps(got, indent=1, sort_keys=True) + "\n")
    assert got == json.loads(path.read_text())


def test_hand_checked_values():
    r = compute()
    # snapshot cost: median of (6, 7, 6) gets, 3 user calls, 700 us DB time; physical reads cost nothing
    # CPU went up by 0, 1, 0 cs: median 0, so nothing is subtracted for it
    assert r["calibration"]["stat"] == {"consistent gets": 6, "user calls": 3}
    m = r["measured"]
    assert m["stat"]["consistent gets"] == 51025 - 1019 - 6 == 50000
    assert m["stat"]["physical reads"] == 48000
    assert m["stat"]["user calls"] == 4
    assert m["time"]["DB time"] == 2912800 - 12100 - 700
    assert m["event_waits"]["cell smart table scan"] == 412
    assert m["event_waits"]["SQL*Net message from client"] == 2
    # an iteration without a stat counts as 0 in the spread
    a = r["aggregate"]["stat"]["consistent gets"]
    assert (a["min"], a["max"], a["n"]) == (0, 50010, 4)
    assert r["aggregate"]["time"]["DB time"]["median"] == 2950000


def test_counter_never_negative():
    m = stats.measured({"stat": {"x": 10}}, {"stat": {"x": 12}}, {"stat": {"x": 5}})
    assert "x" not in m["stat"]
