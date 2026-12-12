"""History: filters and medians in the run list, per-query trend, query names, CSV and zip export."""
import csv
import io
import zipfile

from conftest import SECRET, wait_run

SCAN = "select count(*) from exacmp.t_exacmp where pad like '%X%'"
INDEX = "select * from exacmp.t_exacmp where c1 = :b1"


def _run(client, sql=SCAN, **kw):
    r = client.post("/api/runs", json={"sql": sql, "iterations": 2, "warmups": 1, **kw})
    assert r.status_code == 201, r.text
    return wait_run(client, r.json()["id"])


def test_list_filters_and_medians(client):
    client.post("/api/demo")
    a = _run(client, label="baseline scan")
    b = _run(client, sql=INDEX, binds=[{"name": "b1", "value": "7"}])
    c = _run(client)
    runs = client.get("/api/runs").json()["runs"]
    assert [r["id"] for r in runs] == [c["id"], b["id"], a["id"]]
    row = runs[-1]
    for t in ("ef", "hd"):
        assert row["sides"][t]["n"] == 2 and row["sides"][t]["median_ms"] > 0
        assert row["sides"][t]["plan_hash_values"]
    assert row["hd_vs_ef_pct"] is not None
    ids = lambda **p: [r["id"] for r in client.get("/api/runs", params=p).json()["runs"]]  # noqa: E731
    assert ids(q="C1 = :B1") == [b["id"]]               # case-insensitive substring of the SQL
    assert ids(q="baseline") == [a["id"]]               # label
    assert ids(query_id=a["query_id"]) == [c["id"], a["id"]]
    assert ids(status="failed") == []
    assert ids(demo=True) == [c["id"], b["id"], a["id"]] and ids(demo=False) == []
    today = a["created_at"][:10]
    assert len(ids(since=today, until=today)) == 3
    assert ids(until="2000-01-01") == []


def test_queries_trend_and_name(client):
    client.post("/api/demo")
    a, _, c = _run(client), _run(client, sql=INDEX, binds=[{"name": "b1", "value": "7"}]), _run(client)
    qs = client.get("/api/queries").json()["queries"]
    assert len(qs) == 2
    scan = next(q for q in qs if q["id"] == a["query_id"])
    assert scan["runs"] == 2
    t = client.get(f"/api/queries/{scan['id']}/trend").json()
    assert [p["run_id"] for p in t["points"]] == [a["id"], c["id"]]           # oldest first
    p = t["points"][0]
    assert p["sides"]["ef"]["median_ms"] < p["sides"]["hd"]["median_ms"]
    assert p["systems"]["ef"]["db_name"] == "EFDB" and p["systems"]["hd"]["cell_model"]
    r = client.patch(f"/api/queries/{scan['id']}", json={"name": "  full scan  "})
    assert r.json()["name"] == "full scan"
    assert client.get("/api/runs", params={"q": "full scan"}).json()["runs"][0]["query_name"] == "full scan"
    assert client.get("/api/queries/999/trend").status_code == 404
    assert client.patch("/api/queries/999", json={"name": "x"}).status_code == 404


def test_run_csv(client):
    client.post("/api/demo")
    run = _run(client)
    r = client.get(f"/api/runs/{run['id']}/export.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert f"exacompare_run_{run['id']}.csv" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert {row["seq"] for row in rows} == {"1", "2", "3", "4", "5", "6"}       # 1 warm-up + 2 rounds, both sides
    assert {row["kind"] for row in rows} >= {"stat", "time", "sqlio"}
    elapsed = next(row for row in rows if row["name"] == "DB time")
    assert float(elapsed["elapsed_ms"]) > 0 and elapsed["target"] in ("ef", "hd")
    assert client.get("/api/runs/999/export.csv").status_code == 404


def test_zip_export(client):
    client.post("/api/demo")
    a, b = _run(client), _run(client)
    r = client.get("/api/export.zip", params={"ids": f"{a['id']},{b['id']},999,{a['id']}"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(z.namelist())
    for rid in (a["id"], b["id"]):
        for f in ("run.json", "query.sql", "iterations.csv", "values.csv", "calibration.csv"):
            assert f"run_{rid}/{f}" in names
        assert any(n.startswith(f"run_{rid}/plans/") for n in names)
    assert not any(n.startswith("run_999/") for n in names)
    assert f"Runs: {a['id']}, {b['id']}" in z.read("README.txt").decode()
    assert client.get("/api/export.zip", params={"ids": "1;drop"}).status_code == 422
    assert client.get("/api/export.zip", params={"ids": ",".join(map(str, range(1, 300)))}).status_code == 422


def test_exports_never_hold_the_password(client, settings):
    body = {"dsn": "exa01-scan:1521/svc", "user": "exacmp", "password": SECRET}
    assert client.post("/api/connections/ef", json=body).status_code == 200
    assert client.post("/api/connections/hd", json=body).status_code == 200
    run = _run(client, label="leak check")
    assert run["status"] == "ok"
    texts = [client.get(f"/api/runs/{run['id']}/export.csv").text,
             client.get("/api/runs").text, client.get(f"/api/queries/{run['query_id']}/trend").text]
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/export.zip", params={"ids": run["id"]}).content))
    texts += [z.read(n).decode() for n in z.namelist()]
    assert all(SECRET not in t for t in texts)
