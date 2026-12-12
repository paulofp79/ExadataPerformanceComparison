from conftest import FakeOracleSource

BODY = {"dsn": "exa01-scan:1521/sales_svc", "user": "exacmp", "password": "pw1"}


def test_status_empty(client):
    s = client.get("/api/status").json()
    assert s["ready"] is False and s["demo"] is False
    assert s["targets"]["ef"]["connected"] is False


def test_test_does_not_keep_connection(client):
    r = client.post("/api/connections/ef/test", json=BODY)
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["db_name"] == "FAKE" and info["access_level"] == "full" and info["cells"] == 3
    assert FakeOracleSource.opened[-1].closed
    assert client.get("/api/status").json()["targets"]["ef"]["connected"] is False


def test_connect_both_then_disconnect(client):
    assert client.post("/api/connections/ef", json=BODY).status_code == 200
    assert client.post("/api/connections/hd", json={**BODY, "dsn": "exa02-scan:1521/sales_svc"}).status_code == 200
    s = client.get("/api/status").json()
    assert s["ready"] and s["targets"]["hd"]["info"]["dsn"] == "exa02-scan:1521/sales_svc"
    assert client.delete("/api/connections/ef").status_code == 204
    assert client.get("/api/status").json()["targets"]["ef"]["connected"] is False
    assert client.delete("/api/connections").status_code == 204
    assert not any(s.closed is False for s in FakeOracleSource.opened)


def test_reconnect_closes_previous(client):
    client.post("/api/connections/ef", json=BODY)
    first = FakeOracleSource.opened[-1]
    client.post("/api/connections/ef", json=BODY)
    assert first.closed


def test_user_at_dsn_split(client):
    r = client.post("/api/connections/ef/test", json={"dsn": "scott@exa01-scan:1521/svc", "password": "x"})
    assert r.json()["user"] == "scott" and r.json()["dsn"] == "exa01-scan:1521/svc"


def test_invalid_dsn_and_target(client):
    assert client.post("/api/connections/ef/test", json={**BODY, "dsn": "not a dsn"}).status_code == 422
    assert client.post("/api/connections/xx/test", json=BODY).status_code == 404


def test_saved_connections_and_chips(client):
    client.post("/api/connections/ef", json={**BODY, "sysdba": True, "label": "EF prod"})
    saved = client.get("/api/connections/saved?target=ef").json()["connections"]
    assert len(saved) == 1 and saved[0]["sysdba"] is True and saved[0]["label"] == "EF prod"
    assert "password" not in saved[0]
    assert client.delete(f"/api/connections/saved/{saved[0]['id']}").status_code == 204
    assert client.get("/api/connections/saved").json()["connections"] == []


def test_demo_open_and_disconnect(client):
    r = client.post("/api/demo").json()
    assert set(r["targets"]) == {"ef", "hd"}
    s = client.get("/api/status").json()
    assert s["demo"] and s["ready"]
    client.delete("/api/connections/hd")   # demo pair goes together
    assert client.get("/api/status").json()["targets"]["ef"]["connected"] is False


def test_real_connect_replaces_demo(client):
    client.post("/api/demo")
    client.post("/api/connections/ef", json=BODY)
    s = client.get("/api/status").json()
    assert not s["demo"] and s["targets"]["ef"]["connected"] and not s["targets"]["hd"]["connected"]


def test_demo_at_startup(demo_client):
    s = demo_client.get("/api/status").json()
    assert s["demo"] and s["targets"]["hd"]["info"]["cells"] == 3


def test_spa_fallback_and_api_404(client):
    assert client.get("/api/nope").status_code == 404
    assert client.get("/login").status_code in (200, 404)


def test_unreachable_host_is_a_clear_400(settings):
    """The real OracleSource: a DNS failure is reported, not an internal error."""
    from fastapi.testclient import TestClient

    from app.main import create_app
    with TestClient(create_app(settings)) as c:
        r = c.post("/api/connections/ef/test", json={"dsn": "nohost.invalid:1521/svc", "user": "u", "password": "p"})
    assert r.status_code == 400
    assert "nohost.invalid" in r.json()["error"]


def test_remember_off_is_not_saved(client):
    body = {"dsn": "exa01-scan:1521/svc", "user": "soe", "password": "pw-123", "label": "EF prod"}
    assert client.post("/api/connections/ef", json={**body, "remember": False}).status_code == 200
    assert client.get("/api/connections/saved").json()["connections"] == []
    assert client.post("/api/connections/ef", json=body).status_code == 200
    saved = client.get("/api/connections/saved", params={"target": "ef"}).json()["connections"]
    assert [(c["label"], c["username"]) for c in saved] == [("EF prod", "soe")]
    assert "password" not in saved[0]
