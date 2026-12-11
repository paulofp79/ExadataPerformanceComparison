"""The interface both data sources implement (as in HotBlocks): OracleSource for a real database and
DemoSource for synthetic EF / HD numbers. The API and the engine only ever talk to a Source.
"""
from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

Target = Literal["ef", "hd"]
TARGETS: tuple[Target, ...] = ("ef", "hd")
TARGET_LABEL = {"ef": "EF (all-flash)", "hd": "HD (hard disk)"}

# Views and packages the measurement reads, in the order shown on the login cards.
ACCESS_CHECKS: tuple[str, ...] = (
    "v$mystat", "v$statname", "v$sesstat", "v$sess_time_model", "v$session_event", "v$sql",
    "dbms_xplan", "v$cell", "alter_system",
)


class SourceError(Exception):
    """A user-facing connection or query problem (shown as HTTP 400, through the redactor)."""


class ConnectParams(BaseModel):
    """What the login card sends. The password is only ever held in server memory."""
    dsn: str = Field(min_length=1, max_length=4000)
    user: str = Field(default="", max_length=256)  # may be empty when user@dsn is pasted
    password: str = Field(default="", max_length=1024, repr=False)
    sysdba: bool = False
    config_dir: str | None = Field(default=None, max_length=1024)        # wallet / TNS_ADMIN folder
    wallet_password: str | None = Field(default=None, max_length=1024, repr=False)
    label: str | None = Field(default=None, max_length=80)


class TargetInfo(BaseModel):
    """What a probe finds out about one side. Same shape from both sources (parity tests)."""
    target: Target
    mode: Literal["oracle", "demo"]
    user: str
    dsn: str
    sysdba: bool = False
    version: str
    db_name: str
    instance: str
    host: str
    rac_instances: int
    cells: int
    cell_version: str | None
    cell_model: str | None = None
    statistics_level: str | None
    access: dict[str, bool]
    warnings: list[str] = []

    @property
    def access_level(self) -> str:
        """'full' (everything the measurement needs), 'partial' or 'none'."""
        core = [self.access.get(k, False) for k in ACCESS_CHECKS if k not in ("alter_system", "v$cell")]
        return "full" if all(core) else ("partial" if any(core) else "none")


@runtime_checkable
class Source(Protocol):
    mode: str
    target: Target

    def probe(self) -> TargetInfo: ...

    def close(self) -> None: ...
