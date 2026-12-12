import json

import pytest
from conftest import wait_job, wait_run

from app.engine.setup import SetupOptions, generate_ddl, split_script


def test_ddl_options():
    d = generate_ddl(SetupOptions(compression="archive_high", cell_flash_cache="KEEP", rows=5000, row_size=300,
                                  parallel=16, create_owner=True))
    assert "COLUMN STORE COMPRESS FOR ARCHIVE HIGH" in d and "CELL_FLASH_CACHE KEEP" in d
    assert "VARCHAR2(300)" in d and "ROWNUM <= 5000" in d and "PARALLEL(16)" in d
    assert "NO AUTHENTICATION" in d and "IDENTIFIED" not in d.upper()     # no password, ever
    d2 = generate_ddl(SetupOptions(index_c1=False, gather_stats=False, drop_existing=False))
    assert "CREATE INDEX" not in d2 and "GATHER_TABLE_STATS" not in d2 and "DROP TABLE" not in d2
    assert "CREATE USER" not in d2
    assert "ROW STORE COMPRESS ADVANCED" in generate_ddl(SetupOptions(compression="oltp"))


def test_bad_identifiers_rejected():
    with pytest.raises(ValueError):
        SetupOptions(owner="x; drop user sys")


def test_split_script():
    script = """
-- comment
CREATE TABLE t (a VARCHAR2(10) DEFAULT 'x;y');
INSERT INTO t VALUES ('a;');   -- trailing comment
BEGIN
  NULL;
  -- inside
END;
/
create or replace procedure p as begin null; end;
/
SELECT 1 FROM dual
/
ALTER SESSION ENABLE PARALLEL DML
"""
    s = split_script(script)
    assert s[0] == "CREATE TABLE t (a VARCHAR2(10) DEFAULT 'x;y')"
    assert s[1] == "INSERT INTO t VALUES ('a;')"
    assert s[2] == "BEGIN\n  NULL;\nEND;"
    assert s[3].startswith("create or replace procedure p") and s[3].endswith("end;")
    assert s[4] == "SELECT 1 FROM dual"
    assert s[5] == "ALTER SESSION ENABLE PARALLEL DML" and len(s) == 6
    assert len(split_script(generate_ddl(SetupOptions(create_owner=True)))) == 10


def test_ddl_api(client):
    r = client.post("/api/setup/ddl", json={"rows": 2000, "compression": "query_low"}).json()
    assert "QUERY LOW" in r["ddl"] and r["statements"] >= 7
    assert client.post("/api/setup/ddl", json={"rows": 1}).status_code == 422


def _job(client, **kw):
    ddl = generate_ddl(SetupOptions(rows=50_000, create_owner=True))
    r = client.post("/api/setup/jobs", json={"targets": "both", "ddl": ddl, **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_setup_both_sides_same_segments(client):
    client.post("/api/demo")
    jid = _job(client)
    job = wait_job(client, jid)
    assert job["status"] == "ok"
    ef, hd = job["result"]["ef"], job["result"]["hd"]
    assert ef["done"] == hd["done"] == 10
    assert ef["segments"]["table_blocks"] == hd["segments"]["table_blocks"] > 0
    assert {s["type"] for s in ef["segments"]["segments"]} == {"TABLE", "INDEX"}
    seg = client.get("/api/setup/segments?owner=exacmp&table=t_exacmp").json()["segments"]
    assert seg["ef"]["num_rows"] == 50_000 and seg["hd"]["exists"]
    with client.stream("GET", f"/api/setup/jobs/{jid}/events") as r:
        events = [json.loads(x[6:]) for x in "".join(r.iter_text()).splitlines() if x.startswith("data: ")]
    assert events[0]["type"] == "job_started" and len(events[0]["statements"]) == 10
    assert events[-1]["type"] == "job_finished"
    assert sum(1 for e in events if e["type"] == "statement" and e["phase"] == "done") == 20


def test_setup_one_side_fails_with_masked_password(client):
    body = {"dsn": "h:1521/s", "user": "u", "password": "Setup-Pw-123"}
    client.post("/api/connections/ef", json=body)
    client.post("/api/connections/hd", json=body)
    r = client.post("/api/setup/jobs", json={"targets": "both", "ddl": "CREATE TABLE boom (a NUMBER);"})
    job = wait_job(client, r.json()["id"])
    assert job["status"] == "failed"
    assert job["result"]["ef"]["status"] == "ok" and job["result"]["hd"]["status"] == "failed"
    assert "ORA-01031" in job["result"]["hd"]["error"] and "Setup-Pw-123" not in json.dumps(job)


def test_setup_needs_connection_and_statements(client):
    r = client.post("/api/setup/jobs", json={"targets": "ef", "ddl": "select 1 from dual;"})
    assert r.status_code == 400 and "connect EF" in r.json()["error"]
    client.post("/api/demo")
    assert client.post("/api/setup/jobs", json={"targets": "ef", "ddl": "-- nothing\n"}).status_code == 400


def test_setup_and_runs_exclude_each_other(settings):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from conftest import fake_factory
    with TestClient(create_app(settings.with_(demo_delay=0.3), source_factory=fake_factory)) as c:
        c.post("/api/demo")
        jid = _job(c)
        r = c.post("/api/runs", json={"sql": "select 1 from dual"})
        assert r.status_code == 409 and "setup job" in r.json()["error"]
        assert c.post(f"/api/setup/jobs/{jid}/cancel").json()["cancelling"]
        assert wait_job(c, jid)["status"] == "cancelled"
        rid = c.post("/api/runs", json={"sql": "select 1 from dual", "iterations": 5}).json()["id"]
        assert c.post("/api/setup/jobs", json={"ddl": "select 1 from dual;"}).status_code == 409
        c.post(f"/api/runs/{rid}/cancel")
        wait_run(c, rid)
