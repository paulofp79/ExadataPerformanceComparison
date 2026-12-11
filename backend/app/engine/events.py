"""Live events for runs and setup jobs. Producers are worker threads; SSE readers poll by sequence number.

Every event is also written to SQLite (job_events) so a client that reconnects, or opens a finished run,
replays exactly what it missed. REST stays the source of truth; events only make the UI live.
"""
from __future__ import annotations

import threading
from typing import Any

from ..db import Database
from ..redact import REDACTOR

TERMINAL = {"run_finished", "job_finished"}


class EventHub:
    def __init__(self, db: Database):
        self.db = db
        self._lock = threading.Lock()
        self._seq: dict[str, int] = {}
        self._live: set[str] = set()

    def open(self, owner: str) -> None:
        with self._lock:
            self._live.add(owner)
            self._seq.setdefault(owner, 0)

    def publish(self, owner: str, payload: dict[str, Any]) -> int:
        payload = REDACTOR.obj(payload)
        with self._lock:
            seq = self._seq.get(owner, 0) + 1
            self._seq[owner] = seq
            self.db.add_event(owner, seq, payload)
            if payload.get("type") in TERMINAL:
                self._live.discard(owner)
        return seq

    def since(self, owner: str, after: int) -> list[dict[str, Any]]:
        return self.db.events(owner, after)

    def live(self, owner: str) -> bool:
        return owner in self._live
