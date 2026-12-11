"""SQLite access through stdlib sqlite3 in WAL mode. Hand-written schema, numbered migrations, no ORM."""
from __future__ import annotations

import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
SCHEMA_FILE = Path(__file__).with_name("schema.sql")

# Columns a saved connection may carry. There is deliberately no password among them.
SAVED_FIELDS = ("target", "label", "dsn", "username", "sysdba", "config_dir", "wallet_location")


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        memory = str(path) == ":memory:"
        if not memory:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        if not memory:
            self.conn.execute("PRAGMA journal_mode = WAL")
            os.chmod(self.path, 0o600)
        self.migrate()

    # ---- schema ---------------------------------------------------------------------------
    def migrate(self) -> None:
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError(f"Database {self.path} has schema {version}, newer than this program "
                               f"({SCHEMA_VERSION}). Upgrade ExaCompare.")
        if version < SCHEMA_VERSION:
            self.conn.executescript(SCHEMA_FILE.read_text())
            for step in range(version + 1, SCHEMA_VERSION + 1):
                getattr(self, f"_migrate_v{step}", lambda: None)()
            self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def columns(self, table: str) -> set[str]:
        return {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}

    def tables(self) -> list[str]:
        return [r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]

    def close(self) -> None:
        self.conn.close()

    # ---- saved connections ----------------------------------------------------------------
    def save_connection(self, **kw: Any) -> int:
        unknown = set(kw) - set(SAVED_FIELDS)
        if unknown:   # a password (or anything else) must never reach this table
            raise ValueError(f"not a saved-connection field: {sorted(unknown)}")
        row = {k: kw.get(k) for k in SAVED_FIELDS}
        row["sysdba"] = 1 if row["sysdba"] else 0
        with self._lock:
            self.conn.execute(
                "INSERT INTO saved_connections(target, label, dsn, username, sysdba, config_dir, wallet_location,"
                " last_used) VALUES (:target, :label, :dsn, :username, :sysdba, :config_dir, :wallet_location, :now)"
                " ON CONFLICT(target, dsn, username, sysdba) DO UPDATE SET last_used = :now,"
                " label = COALESCE(:label, label), config_dir = :config_dir, wallet_location = :wallet_location",
                {**row, "now": utcnow()})
            return self.conn.execute(
                "SELECT id FROM saved_connections WHERE target = ? AND dsn = ? AND username = ? AND sysdba = ?",
                (row["target"], row["dsn"], row["username"], row["sysdba"])).fetchone()[0]

    def list_connections(self, target: str | None = None, limit: int = 8) -> list[dict[str, Any]]:
        sql = "SELECT * FROM saved_connections"
        args: tuple = ()
        if target:
            sql += " WHERE target = ?"
            args = (target,)
        rows = self.conn.execute(sql + " ORDER BY last_used DESC, id DESC LIMIT ?", (*args, limit)).fetchall()
        return [{**dict(r), "sysdba": bool(r["sysdba"])} for r in rows]

    def delete_connection(self, cid: int) -> bool:
        with self._lock:
            return self.conn.execute("DELETE FROM saved_connections WHERE id = ?", (cid,)).rowcount > 0
