"""The in-memory registry of the two connected targets. Passwords live only inside the sources held here."""
from __future__ import annotations

import logging
import threading
from typing import Callable

from ..config import Settings
from ..oracle.demo_source import DemoSource
from ..oracle.source import TARGETS, ConnectParams, Source, SourceError, Target, TargetInfo
from ..redact import REDACTOR, Redactor

log = logging.getLogger("exacompare")

SourceFactory = Callable[[Target, ConnectParams, Settings], Source]


def oracle_factory(target: Target, params: ConnectParams, settings: Settings) -> Source:
    from ..oracle.oracle_source import OracleSource
    return OracleSource(target, params, thick=settings.thick, lib_dir=settings.lib_dir,
                        call_timeout_ms=settings.timeout_s * 1000)


def banner_line(info: TargetInfo) -> str:
    who = f"{info.user}{' as SYSDBA' if info.sysdba else ''}@{info.dsn}"
    cells = f"{info.cells} cells {info.cell_version or '?'}" if info.cells else "no cells visible"
    return (f"{info.target.upper()}: {who} - {info.mode}, {info.db_name} {info.version}, "
            f"{info.rac_instances} instance(s), {cells}, access {info.access_level}")


class TargetRegistry:
    def __init__(self, settings: Settings, factory: SourceFactory = oracle_factory, redactor: Redactor = REDACTOR):
        self.settings = settings
        self.factory = factory
        self.redactor = redactor
        self._lock = threading.Lock()
        self._sources: dict[Target, Source] = {}
        self._info: dict[Target, TargetInfo] = {}
        self._secrets: dict[Target, tuple[str | None, ...]] = {}   # what each connected source registered

    # ---- connect ----------------------------------------------------------------------------
    def _release(self, secrets: tuple[str | None, ...]) -> None:
        for s in secrets:
            self.redactor.remove(s)

    def _open(self, target: Target, params: ConnectParams) -> tuple[Source, TargetInfo, tuple[str | None, ...]]:
        secrets = (params.password, params.wallet_password)
        for s in secrets:
            self.redactor.add(s)
        src = None
        try:
            src = self.factory(target, params, self.settings)
            return src, src.probe(), secrets
        except Exception as exc:
            if src is not None:
                src.close()
            # mask the message while the password is still registered, then let the password go
            msg = self.redactor.text(str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__)
            self._release(secrets)
            raise SourceError(msg) from None

    def test(self, target: Target, params: ConnectParams) -> TargetInfo:
        src, info, secrets = self._open(target, params)
        src.close()
        self._release(secrets)
        return info

    def connect(self, target: Target, params: ConnectParams) -> TargetInfo:
        src, info, secrets = self._open(target, params)
        with self._lock:
            old = self._sources.get(target)
            old_secrets = self._secrets.pop(target, ())
            # a demo pair is all-or-nothing: connecting a real side drops the demo
            if any(s.mode == "demo" for s in self._sources.values()):
                old = None
                self._close_all_locked()
            self._sources[target], self._info[target], self._secrets[target] = src, info, secrets
        if old is not None:
            old.close()
        self._release(old_secrets)
        log.info("connected %s", banner_line(info))
        return info

    def load_demo(self) -> list[TargetInfo]:
        with self._lock:
            self._close_all_locked()
            for t in TARGETS:
                src = DemoSource(t, sleep_scale=self.settings.demo_delay)
                self._sources[t], self._info[t] = src, src.probe()
            infos = [self._info[t] for t in TARGETS]
        for i in infos:
            log.info("demo %s", banner_line(i))
        return infos

    # ---- disconnect -------------------------------------------------------------------------
    def _close_all_locked(self) -> None:
        for s in self._sources.values():
            s.close()
        for secrets in self._secrets.values():
            self._release(secrets)
        self._sources.clear()
        self._info.clear()
        self._secrets.clear()

    def disconnect(self, target: Target | None = None) -> None:
        with self._lock:
            if target is None:
                self._close_all_locked()
                return
            src = self._sources.pop(target, None)
            self._info.pop(target, None)
            secrets = self._secrets.pop(target, ())
            if src is not None and src.mode == "demo":   # the demo pair goes together
                self._close_all_locked()
        if src is not None:
            src.close()
        self._release(secrets)

    # ---- state ------------------------------------------------------------------------------
    def get(self, target: Target) -> Source | None:
        return self._sources.get(target)

    def info(self, target: Target) -> TargetInfo | None:
        return self._info.get(target)

    @property
    def demo(self) -> bool:
        return any(s.mode == "demo" for s in self._sources.values())

    @property
    def ready(self) -> bool:
        return all(t in self._sources for t in TARGETS)
