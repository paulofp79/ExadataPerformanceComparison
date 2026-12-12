"""Init parameters EF vs HD: status rules, the API, recording with runs, and the Compare finding."""
from conftest import SECRET, wait_run

from app.engine.params import compare, differences, status

G = str(64 * 1024 ** 3)


def p(value, display=None):
    return {"value": value, "display": display or value, "is_default": False}


def test_status_rules():
    assert status(p("TRUE"), p("true")) == "same"
    assert status(p(G), p(str(60 * 1024 ** 3))) == "close"               # 64G vs 60G, within 10%
    assert status(p("8"), p("4")) == "differs"
    assert status(p("0"), p("8")) == "differs"
    assert status(p("MANUAL"), p("AUTO")) == "differs"
    assert status(p("8"), None) == "missing"


def test_compare_groups_and_counts():
    out = compare([{"name": "cpu_count", **p("48")}, {"name": "db_writer_processes", **p("8")}],
                  [{"name": "cpu_count", **p("48")}, {"name": "db_writer_processes", **p("4")},
                   {"name": "_serial_direct_read", **p("always")}])
    assert [r["name"] for r in out["rows"]] == ["cpu_count", "db_writer_processes", "_serial_direct_read"]
    assert out["counts"] == {"same": 1, "close": 0, "differs": 1, "missing": 1}
    assert out["rows"][1]["group"] == "CPU and processes" and out["rows"][1]["note"]
    one_side = compare([{"name": "cpu_count", **p("48")}], None)
    assert one_side["rows"][0]["status"] == "missing"
    assert differences({"db_writer_processes": p("8")}, {"db_writer_processes": p("4")}) == [("db_writer_processes", "8", "4")]
    assert differences(None, {"x": p("1")}) == []


def test_parameters_api_on_demo(demo_client):
    out = demo_client.get("/api/parameters").json()
    by = {r["name"]: r for r in out["rows"]}
    assert out["errors"] == {} and out["instances"] == {"ef": "efdb1", "hd": "hddb1"}
    assert by["db_writer_processes"]["status"] == "differs"
    assert by["sga_max_size"]["status"] == "close"
    assert by["cpu_count"]["status"] == "same"
    assert by["sga_max_size"]["ef"]["display"] == "64G"
    assert set(out["counts"]) == {"same", "close", "differs", "missing"} and out["counts"]["differs"] >= 3


def test_parameters_api_partial(client):
    client.post("/api/connections/ef", json={"dsn": "h:1/s", "user": "exacmp", "password": SECRET})
    client.post("/api/connections/hd", json={"dsn": "h:1/s", "user": "noparams", "password": SECRET})
    out = client.get("/api/parameters").json()
    assert "ORA-00942" in out["errors"]["hd"] and SECRET not in str(out)
    assert all(r["status"] == "missing" for r in out["rows"])
    # a run still works without HD's parameters, and records EF's
    r = client.post("/api/runs", json={"sql": "select count(*) from t where pad like '%X%'", "iterations": 1, "warmups": 0})
    run = wait_run(client, r.json()["id"])
    assert run["status"] == "ok"
    assert run["targets"]["ef"]["parameters"]["cpu_count"]["value"] == "48"
    assert "parameters" not in run["targets"]["hd"]


def test_run_records_parameters_and_compare_warns(demo_client):
    r = demo_client.post("/api/runs", json={"sql": "select count(*) from t where pad like '%X%'", "iterations": 2, "warmups": 0})
    run = wait_run(demo_client, r.json()["id"])
    assert run["targets"]["hd"]["parameters"]["db_writer_processes"]["display"] == "4"
    c = demo_client.get("/api/compare", params={"run": run["id"]}).json()
    f = next(x for x in c["findings"] if x["rule"] == "params_differ")
    assert f["severity"] == "warn" and "db_writer_processes 8 vs 4" in f["detail"]
    assert "sga_max_size" not in f["detail"]                              # close, not different
    same = demo_client.get("/api/compare", params={"a": f"{run['id']}:ef", "b": f"{run['id']}:ef"}).json()
    assert not any(x["rule"] == "params_differ" for x in same["findings"])
