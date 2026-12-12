"""Secret redaction for everything that leaves the process: logs, errors, SSE events, API responses.

Passwords are registered here while a connection (or a connection attempt) holds them and are masked wherever they
appear. Registration is counted, so the same password on EF and HD stays masked until both let it go.
"""
from __future__ import annotations

import logging
import threading
from typing import Any, Iterable

MASK = "********"


class Redactor:
    def __init__(self, secrets: Iterable[str] = ()):
        self._lock = threading.Lock()
        self._secrets: list[str] = []
        self._counts: dict[str, int] = {}
        for s in secrets:
            self.add(s)

    def add(self, secret: str | None) -> None:
        # Short secrets over-mask ordinary text; that is the safe direction.
        if not secret:
            return
        with self._lock:
            self._counts[secret] = self._counts.get(secret, 0) + 1
            if secret not in self._secrets:
                self._secrets = sorted([*self._secrets, secret], key=len, reverse=True)

    def remove(self, secret: str | None) -> None:
        """Release one add(); the secret leaves memory when nothing holds it any more."""
        if not secret:
            return
        with self._lock:
            n = self._counts.get(secret, 0) - 1
            if n > 0:
                self._counts[secret] = n
                return
            self._counts.pop(secret, None)
            self._secrets = [s for s in self._secrets if s != secret]

    def clear(self) -> None:
        with self._lock:
            self._secrets, self._counts = [], {}

    def __bool__(self) -> bool:
        return bool(self._secrets)

    def text(self, s: str) -> str:
        for secret in self._secrets:
            if secret in s:
                s = s.replace(secret, MASK)
        return s

    def obj(self, value: Any) -> Any:
        """Redact recursively inside dicts, lists and tuples."""
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {k: self.obj(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return type(value)(self.obj(v) for v in value)
        return value


# One process-wide redactor: every target registers its password here.
REDACTOR = Redactor()


class RedactingFilter(logging.Filter):
    """Formats the record once, masks secrets, and freezes the result into msg."""

    def __init__(self, redactor: Redactor = REDACTOR):
        super().__init__()
        self.redactor = redactor

    def filter(self, record: logging.LogRecord) -> bool:
        if self.redactor:
            try:
                msg = record.getMessage()
            except Exception:  # noqa: BLE001
                msg = str(record.msg)
            if record.exc_info and not record.exc_text:
                record.exc_text = logging.Formatter().formatException(record.exc_info)
            record.msg, record.args = self.redactor.text(msg), None
            if record.exc_text:
                record.exc_text = self.redactor.text(record.exc_text)
        return True


def install_log_redaction(redactor: Redactor = REDACTOR) -> None:
    """Attach the filter to every handler of the root logger (and uvicorn's)."""
    flt = RedactingFilter(redactor)
    for name in ("", "uvicorn", "uvicorn.error", "uvicorn.access", "exacompare"):
        for h in logging.getLogger(name).handlers:
            if not any(isinstance(f, RedactingFilter) for f in h.filters):
                h.addFilter(flt)
