"""Login for network access: off on loopback, required (with CSRF) when exposed, scrypt hashes, lockout."""
import pytest
from fastapi.testclient import TestClient

from app.__main__ import main
from app.auth import AUTH_COOKIE, CSRF_COOKIE, MAX_FAILURES, hash_password, verify_password
from app.config import Settings
from app.db import Database
from app.main import create_app
from conftest import fake_factory

PW = "correct horse battery"


@pytest.fixture
def auth_client(settings):
    s = Settings(db_path=settings.db_path, demo_delay=0).for_host("0.0.0.0")
    assert s.auth and s.tls and s.secure_cookies
    db = Database(s.db_path)
    db.set_login("admin", hash_password(PW))
    db.close()
    # TestClient talks plain http; secure cookies would not be sent back, so keep them off here
    from dataclasses import replace
    with TestClient(create_app(replace(s, secure_cookies=False), source_factory=fake_factory),
                    base_url="https://testserver") as c:
        yield c


def test_hash_roundtrip():
    h = hash_password(PW)
    assert h.startswith("scrypt$") and PW not in h
    assert verify_password(PW, h) and not verify_password("nope", h) and not verify_password(PW, None)


def test_loopback_needs_no_login(client):
    st = client.get("/api/auth/state").json()
    assert st == {"auth_enabled": False, "user": None, "tls": False}
    assert client.get("/api/runs").status_code == 200
    assert client.post("/api/auth/login", json={"username": "a", "password": "b"}).status_code == 400


def test_login_required_and_csrf(auth_client):
    c = auth_client
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/auth/state").json()["auth_enabled"] is True
    assert c.get("/api/runs").status_code == 401
    assert c.post("/api/demo").status_code == 401
    assert c.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401
    r = c.post("/api/auth/login", json={"username": "admin", "password": PW})
    assert r.status_code == 200 and r.json()["user"] == "admin"
    csrf = r.json()["csrf"]
    assert c.cookies.get(CSRF_COOKIE) == csrf and c.cookies.get(AUTH_COOKIE)
    assert "httponly" in r.headers.get_list("set-cookie")[0].lower()
    assert c.get("/api/runs").status_code == 200
    assert c.get("/api/runs").headers["strict-transport-security"]
    assert c.post("/api/demo").status_code == 403                          # no CSRF header
    assert c.post("/api/demo", headers={"X-CSRF-Token": "x"}).status_code == 403
    assert c.post("/api/demo", headers={"X-CSRF-Token": csrf}).status_code == 200
    assert c.get("/api/auth/state").json()["user"] == "admin"
    assert c.post("/api/auth/logout").status_code == 403
    assert c.post("/api/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 200
    assert c.get("/api/runs").status_code == 401


def test_deleted_login_is_logged_out(auth_client, settings):
    auth_client.post("/api/auth/login", json={"username": "admin", "password": PW})
    assert auth_client.get("/api/runs").status_code == 200
    db = Database(settings.db_path)
    db.delete_login("admin")
    db.close()
    assert auth_client.get("/api/runs").status_code == 401


def test_lockout(auth_client):
    for _ in range(MAX_FAILURES):
        assert auth_client.post("/api/auth/login", json={"username": "admin", "password": "x"}).status_code == 401
    r = auth_client.post("/api/auth/login", json={"username": "admin", "password": PW})
    assert r.status_code == 429


def test_cli_logins(tmp_path, monkeypatch, capsys):
    import io
    monkeypatch.setenv("EXACOMPARE_DB", str(tmp_path / "x.db"))
    monkeypatch.setattr("sys.stdin", io.StringIO("short\n"))
    assert main(["set-login"]) == 2 and "at least" in capsys.readouterr().err
    monkeypatch.setattr("sys.stdin", io.StringIO(PW + "\n"))
    assert main(["set-login", "--user", "dba1"]) == 0 and "Created login 'dba1'" in capsys.readouterr().out
    monkeypatch.setattr("sys.stdin", io.StringIO(PW + "!\n"))
    assert main(["set-login", "--user", "dba1"]) == 0 and "Updated" in capsys.readouterr().out
    assert main(["logins"]) == 0 and "dba1" in capsys.readouterr().out
    assert PW.encode() not in (tmp_path / "x.db").read_bytes()
    assert main(["delete-login", "dba1"]) == 0
    assert main(["delete-login", "dba1"]) == 1
    assert main(["set-login", "--user", "1bad"]) == 2


def test_network_bind_needs_a_login(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("EXACOMPARE_DB", str(tmp_path / "y.db"))
    assert main(["--host", "0.0.0.0"]) == 2
    err = capsys.readouterr().err
    assert "set-login" in err and "ssh -N -L" in err


def test_tls_settings(monkeypatch, tmp_path):
    from app.config import load_settings
    monkeypatch.setenv("EXACOMPARE_DB", str(tmp_path / "z.db"))
    s = load_settings()
    assert not s.auth and not s.tls
    monkeypatch.setenv("EXACOMPARE_TLS", "off")
    s = load_settings().for_host("10.1.2.3")
    assert s.auth and not s.tls and s.secure_cookies
    monkeypatch.setenv("EXACOMPARE_TLS", "maybe")
    with pytest.raises(SystemExit):
        load_settings()
    monkeypatch.delenv("EXACOMPARE_TLS")
    monkeypatch.setenv("EXACOMPARE_AUTH", "on")
    assert load_settings().auth


def test_self_signed_cert(tmp_path):
    import shutil
    if not shutil.which("openssl"):
        pytest.skip("openssl not installed")
    from app.tls import ensure_self_signed, fingerprint
    cert, key = ensure_self_signed(tmp_path / "tls", ["exa-tools.example"])
    assert cert.is_file() and (key.stat().st_mode & 0o777) == 0o600
    assert ensure_self_signed(tmp_path / "tls") == (cert, key)          # created once
    assert ":" in fingerprint(cert)
