import json

from conftest import wait_run

from app.engine.runner import plan_rounds

SCAN = "select count(*) from t_exacmp where pad like '%X%'"
INDEX = "select * from t_exacmp where c1 = :b1"


def _start(client, **kw):
    body = {"sql": SCAN, "iterations": 3, "warmups": 1, **kw}
    r = client.post("/api/runs", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_plan_rounds_abba():
    p = plan_rounds(1, 2)
    assert [(s, t, w) for s, t, w in p] == [(1, "ef", True), (2, "hd", True), (3, "hd", False), (4, "ef", False),
                                            (5, "ef", False), (6, "hd", False)]


def test_needs_both_targets(client):
    r = client.post("/api/runs", json={"sql": SCAN})
    assert r.status_code == 400 and "connect both" in r.json()["error"]


def test_demo_run_end_to_end(client):
    client.post("/api/demo")
    rid = _start(client)
    run = wait_run(client, rid)
    assert run["status"] == "ok" and run["demo"] is True
    its = run["iterations"]
    assert len(its) == 8 and sum(i["warmup"] for i in its) == 2
    assert all(i["status"] == "ok" and i["sql_id"] and i["plan_hash_value"] for i in its)
    s = run["summary"]
    assert s["ef"]["iterations"] == 3 and s["hd"]["iterations"] == 3
    assert s["hd"]["elapsed_ms"]["median"] > s["ef"]["elapsed_ms"]["median"]
    assert s["ef"]["values"]["stat"]["cell physical IO bytes eligible for predicate offload"]["median"] > 0
    assert "io_cell_offload_eligible_bytes" in s["ef"]["values"]["sqlio"]
    plans = client.get(f"/api/runs/{rid}/plans").json()["plans"]
    assert {p["target"] for p in plans} == {"ef", "hd"}
    assert "TABLE ACCESS STORAGE FULL" in plans[0]["plan_text"]
    assert run["params"]["iterations"] == 3 and "sql" not in run["params"]
    assert run["sql_text"] == SCAN
    assert its[0]["stats"]["consistent gets"] > 0


def test_calibration_is_subtracted_exactly(client):
    """The demo adds a known snapshot cost; the stored delta must equal the workload alone."""
    client.post("/api/demo")
    rid = _start(client, sql=INDEX, binds=[{"name": "b1", "type": "number", "value": "42"}], warmups=0, iterations=1)
    run = wait_run(client, rid)
    v = run["summary"]["ef"]["values"]["stat"]
    rows = run["iterations"][0]["rows"]
    assert v["consistent gets"]["median"] == rows * 3       # 6 gets per snapshot removed (+-0 noise)
    assert "user calls" in v and v["execute count"]["median"] == 1


def test_sse_replays_until_finished(client):
    client.post("/api/demo")
    rid = _start(client, iterations=1, warmups=0)
    wait_run(client, rid)
    with client.stream("GET", f"/api/runs/{rid}/events") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        text = "".join(r.iter_text())
    events = [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]
    types = [e["type"] for e in events]
    assert types[0] == "run_started" and types[-1] == "run_finished"
    assert types.count("iteration") == 2
    assert [e["seq"] for e in events if e["type"] == "iteration"] == [1, 2]    # iteration seq kept
    with client.stream("GET", f"/api/runs/{rid}/events", headers={"Last-Event-ID": str(events[-2]["eid"])}) as r:
        again = [line for line in "".join(r.iter_text()).splitlines() if line.startswith("data: ")]
    assert len(again) == 1


def test_validation(client):
    client.post("/api/demo")
    assert client.post("/api/runs", json={"sql": "delete from t"}).status_code == 422
    assert client.post("/api/runs", json={"sql": SCAN, "alter_session": ["drop table t"]}).status_code == 422
    assert client.post("/api/runs", json={"sql": SCAN, "iterations": 0}).status_code == 422
    assert client.post("/api/runs", json={"sql": SCAN, "binds": [{"name": "1bad", "value": "x"}]}).status_code == 422


def test_failed_iteration_stops_run_and_masks_password(client):
    body = {"dsn": "h:1521/s", "user": "u", "password": "Secr3t-Run-Pw"}
    client.post("/api/connections/ef", json=body)
    client.post("/api/connections/hd", json=body)
    rid = _start(client, sql="select * from boom")
    run = wait_run(client, rid)
    assert run["status"] == "failed" and "ORA-00942" in run["error"]
    assert "Secr3t-Run-Pw" not in json.dumps(run)
    assert len(run["iterations"]) == 1


def test_one_run_at_a_time_and_cancel(settings):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from conftest import fake_factory
    with TestClient(create_app(settings.with_(demo_delay=0.2), source_factory=fake_factory)) as c:
        c.post("/api/demo")
        rid = _start(c, iterations=20)
        assert c.post("/api/runs", json={"sql": SCAN}).status_code == 409
        assert c.post(f"/api/runs/{rid}/cancel").json()["cancelling"] is True
        run = wait_run(c, rid)
        assert run["status"] == "cancelled" and len(run["iterations"]) < 42


def test_delete_run(client):
    client.post("/api/demo")
    rid = _start(client, iterations=1, warmups=0)
    wait_run(client, rid)
    assert client.delete(f"/api/runs/{rid}").status_code == 204
    assert client.get(f"/api/runs/{rid}").status_code == 404
    assert client.get("/api/runs").json()["runs"] == []


def test_interrupted_runs_marked_on_startup(settings):
    from app.db import Database
    db = Database(settings.db_path)
    qid = db.query_id("h", "select 1 from dual")
    rid = db.create_run(qid, {}, {}, None, True)
    db.close()
    from fastapi.testclient import TestClient

    from app.main import create_app
    with TestClient(create_app(settings)) as c:
        assert c.get(f"/api/runs/{rid}").json()["status"] == "interrupted"


def test_compare_api(client):
    client.post("/api/demo")
    rid = _start(client, sql=INDEX, binds=[{"name": "b1", "value": "1"}])
    wait_run(client, rid)
    r = client.get(f"/api/compare?run={rid}").json()
    assert r["a"]["target"] == "ef" and r["b"]["target"] == "hd" and r["same_sql"]
    assert r["findings"][0]["rule"] == "speed"
    assert any(f["rule"] == "single_block_latency" for f in r["findings"])
    assert {p["target"] for p in r["a"]["plans"]} == {"ef"}
    assert len(r["elapsed"]["a"]) == 3
    # explicit sides, and two runs on the same side
    rid2 = _start(client)
    wait_run(client, rid2)
    r2 = client.get(f"/api/compare?a={rid}:hd&b={rid2}:hd").json()
    assert r2["a"]["name"] == f"HD run {rid}" and r2["same_sql"] is False
    assert client.get("/api/compare?a=1:xx&b=1:hd").status_code == 422
    assert client.get("/api/compare?run=999").status_code == 404


def test_compare_stats_filter(client):
    client.post("/api/demo")
    rid = _start(client)
    wait_run(client, rid)
    rows = client.get(f"/api/compare/stats?run={rid}").json()["rows"]
    assert {r["kind"] for r in rows} >= {"stat", "time", "event_us", "sqlio"}
    cell = client.get(f"/api/compare/stats?run={rid}&name=%25CELL%25").json()["rows"]
    assert cell and all("cell" in r["name"].lower() for r in cell)
    assert client.get(f"/api/compare/stats?run={rid}&kind=time").json()["rows"][0]["kind"] == "time"


def test_reads_while_a_run_writes(settings):
    """REST reads from the server threads while the run thread writes: separate SQLite connections."""
    from concurrent.futures import ThreadPoolExecutor

    from fastapi.testclient import TestClient

    from app.main import create_app
    from conftest import fake_factory
    with TestClient(create_app(settings.with_(demo_delay=0.01), source_factory=fake_factory)) as c:
        c.post("/api/demo")
        rid = _start(c, iterations=15)
        with ThreadPoolExecutor(4) as ex:
            codes = list(ex.map(lambda _: c.get(f"/api/runs/{rid}").status_code, range(24)))
        assert set(codes) == {200}
        assert wait_run(c, rid)["status"] == "ok"
