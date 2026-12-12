"""The interface both data sources implement (as in HotBlocks): OracleSource for a real database and
DemoSource for synthetic EF / HD numbers. The API and the engine only ever talk to a Source.
"""
from __future__ import annotations

from typing import Callable, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

Target = Literal["ef", "hd"]
TARGETS: tuple[Target, ...] = ("ef", "hd")
TARGET_LABEL = {"ef": "EF (all-flash)", "hd": "HD (hard disk)"}

# Views and packages the measurement reads, in the order shown on the login cards.
ACCESS_CHECKS: tuple[str, ...] = (
    "v$mystat", "v$statname", "v$sesstat", "v$sess_time_model", "v$session_event", "v$sql",
    "dbms_xplan", "v$cell", "v$cell_config", "alter_system",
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
    remember: bool = True              # save it (never the password) under Saved connections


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
        core = [self.access.get(k, False) for k in ACCESS_CHECKS if k not in ("alter_system", "v$cell", "v$cell_config")]
        return "full" if all(core) else ("partial" if any(core) else "none")


@runtime_checkable
class Source(Protocol):
    mode: str
    target: Target

    def probe(self) -> TargetInfo: ...

    def run_iteration(self, spec: "IterationSpec") -> "IterationRaw": ...

    def run_script(self, statements: list[str], on_statement: "StatementCallback") -> None: ...

    def segment_info(self, owner: str, table: str) -> "SegmentInfo": ...

    def parameters(self) -> list["Parameter"]: ...

    def cancel(self) -> None: ...

    def close(self) -> None: ...


# ---------------------------------------------------------------------------------------------------
# Measured iterations (milestone 2)
# ---------------------------------------------------------------------------------------------------
class Bind(BaseModel):
    name: str = Field(min_length=1, max_length=30, pattern=r"^[A-Za-z][A-Za-z0-9_$#]*$")
    type: Literal["string", "number"] = "string"
    value: str | None = Field(default=None, max_length=4000)

    def python_value(self):
        if self.value is None or self.value == "":
            return None
        if self.type == "number":
            v = float(self.value)
            return int(v) if v.is_integer() and "." not in self.value else v
        return self.value


class IterationSpec(BaseModel):
    """One measured execution in one fresh session."""
    run_id: int
    seq: int
    sql: str                      # the user's SQL, untagged
    binds: list[Bind] = []
    alter_session: list[str] = []
    count_only: bool = False      # wrap in SELECT COUNT(*) instead of fetching every row
    arraysize: int = 500
    flush_cache: bool = False
    gather_stats: bool = False    # add the GATHER_PLAN_STATISTICS hint


class CursorInfo(BaseModel):
    sql_id: str | None = None
    child_number: int | None = None
    plan_hash_value: int | None = None
    sqlio: dict[str, float] = {}  # the V$SQL I/O columns (cumulative for this cursor; one execution here)


class IterationRaw(BaseModel):
    """What a source returns for one iteration. The engine turns it into deltas (engine/stats.py)."""
    elapsed_ms: float
    rows: int
    calibration: list[dict[str, dict[str, float]]]   # >= 2 back-to-back snapshots; the last is 'before'
    after: dict[str, dict[str, float]]
    cursor: CursorInfo
    plan_format: str | None = None
    plan_text: str | None = None
    notes: list[str] = []


# ---------------------------------------------------------------------------------------------------
# Setup (milestone 4)
# ---------------------------------------------------------------------------------------------------
class Segment(BaseModel):
    name: str
    type: str
    bytes: float
    blocks: float


class SegmentInfo(BaseModel):
    owner: str
    table: str
    exists: bool
    num_rows: float | None = None
    last_analyzed: str | None = None
    compression: str | None = None
    compress_for: str | None = None
    cell_flash_cache: str | None = None
    segments: list[Segment] = []
    total_bytes: float = 0
    total_blocks: float = 0
    table_blocks: float = 0


# on_statement(index, phase 'started' | 'done', elapsed_ms, rowcount) -> False to stop
StatementCallback = Callable[..., bool]


# ---------------------------------------------------------------------------------------------------
# Init parameters (compared EF vs HD after connecting, and recorded with every run)
# ---------------------------------------------------------------------------------------------------
class Parameter(BaseModel):
    name: str
    value: str | None = None           # V$PARAMETER.VALUE (bytes for sizes)
    display: str | None = None         # V$PARAMETER.DISPLAY_VALUE (e.g. 64G)
    is_default: bool = True
