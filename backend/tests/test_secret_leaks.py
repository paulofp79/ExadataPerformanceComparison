"""The password must never reach disk, SQLite, logs, API responses or error messages."""
import logging

from conftest import SECRET


def _all_bytes(path):
    out = b""
    for f in path.rglob("*"):
        if f.is_file():
            out += f.read_bytes()
    return out


def test_password_never_written(client, settings, caplog):
    caplog.set_level(logging.DEBUG)
    body = {"dsn": "exa01-scan:1521/svc", "user": "exacmp", "password": SECRET, "wallet_password": SECRET + "w"}
    responses = [client.post("/api/connections/ef/test", json=body),
                 client.post("/api/connections/ef", json=body),
                 client.post("/api/connections/hd", json={**body, "user": f"exacmp/{SECRET}@x"} | {"dsn": ""}),
                 client.get("/api/status"), client.get("/api/connections/saved")]
    for r in responses:
        assert SECRET not in r.text
    client.delete("/api/connections")
    data = _all_bytes(settings.data_dir)
    assert data, "the data folder should hold the SQLite files"
    assert SECRET.encode() not in data
    assert SECRET not in caplog.text


def test_password_in_oracle_error_is_masked(client):
    client.post("/api/connections/ef/test", json={"dsn": "h/s", "user": "u", "password": SECRET})  # registers it
    r = client.post("/api/connections/hd/test", json={"dsn": "h/s", "user": "u", "password": "wrong"})
    assert r.status_code == 400 and "ORA-01017" in r.json()["error"]
    assert "wrong" not in r.json()["error"]
