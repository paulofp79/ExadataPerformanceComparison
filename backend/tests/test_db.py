import sqlite3

import pytest

from app.db import SCHEMA_VERSION, Database


def test_schema_and_wal(tmp_path):
    db = Database(tmp_path / "x.db")
    assert db.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    for t in ("saved_connections", "queries", "runs", "iterations", "iteration_values", "calibrations", "plans",
              "setup_jobs", "job_events"):
        assert t in db.tables()
    db.close()


def test_no_password_column_anywhere(tmp_path):
    db = Database(tmp_path / "x.db")
    for t in db.tables():
        assert not any("pass" in c.lower() or "secret" in c.lower() for c in db.columns(t)), t


def test_save_connection_rejects_password(tmp_path):
    db = Database(tmp_path / "x.db")
    with pytest.raises(ValueError):
        db.save_connection(target="ef", dsn="h/s", username="u", password="x")


def test_saved_connection_upsert_and_order(tmp_path):
    db = Database(tmp_path / "x.db")
    a = db.save_connection(target="ef", dsn="h1/s", username="U")
    db.save_connection(target="hd", dsn="h2/s", username="U")
    assert db.save_connection(target="ef", dsn="h1/s", username="U") == a
    assert [c["dsn"] for c in db.list_connections("ef")] == ["h1/s"]
    assert len(db.list_connections()) == 2
    assert db.delete_connection(a) and not db.delete_connection(a)


def test_newer_schema_refused(tmp_path):
    p = tmp_path / "x.db"
    c = sqlite3.connect(p)
    c.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    c.close()
    with pytest.raises(RuntimeError, match="newer"):
        Database(p)


def test_reopen_is_idempotent(tmp_path):
    Database(tmp_path / "x.db").close()
    Database(tmp_path / "x.db").close()


def test_upgrade_from_schema_1_adds_logins(tmp_path):
    import sqlite3
    from app.db import SCHEMA_VERSION, Database
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("CREATE TABLE queries (id INTEGER PRIMARY KEY, sql_hash TEXT NOT NULL UNIQUE, sql_text TEXT NOT NULL,"
                      " name TEXT, first_seen TEXT NOT NULL); PRAGMA user_version = 1;")
    old.close()
    db = Database(path)
    assert "logins" in db.tables()
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 2
    assert db.set_login("admin", "scrypt$x") is True and db.set_login("admin", "scrypt$y") is False
    assert db.login_hash("admin") == "scrypt$y" and [r["username"] for r in db.list_logins()] == ["admin"]
    db.close()
