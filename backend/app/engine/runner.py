"""Test runs: the same SQL on EF and HD, one fresh session per iteration, deltas stored per iteration.

Order per round alternates EF,HD then HD,EF (ABBA), so neither side always runs first after the other.
Warm-up rounds run the same way and are stored, flagged, and left out of every comparison.
One run at a time: two runs at once would measure each other.
"""
from __future__ import annotations

import logging
import threading
from typing import Any

import oracledb
from pydantic import BaseModel, Field, field_validator

from ..db import Database
from ..oracle.source import TARGETS, Bind, IterationSpec, SourceError, Target
from ..redact import REDACTOR
from . import params, sqltext, stats
from .events import EventHub
from .targets import TargetRegistry

log = logging.getLogger("exacompare.runner")

# Stats shown live in the iteration table (the full set is in the stats API).
LIVE_STATS = ("consistent gets", "physical reads", "cell physical IO bytes eligible for predicate offload",
              "cell physical IO interconnect bytes returned by smart scan", "cell flash cache read hits")


class RunRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=200_000)
    binds: list[Bind] = []
    alter_session: list[str] = Field(default=[], max_length=50)
    iterations: int = Field(default=5, ge=1, le=200)
    warmups: int = Field(default=1, ge=0, le=20)
    count_only: bool = False
    arraysize: int = Field(default=500, ge=1, le=100_000)
    flush_cache: bool = False
    gather_stats: bool = False
    label: str | None = Field(default=None, max_length=120)

    @field_validator("sql")
    @classmethod
    def _query_only(cls, v: str) -> str:
        if not sqltext.is_query(v):
            raise ValueError("only queries (SELECT or WITH) can be measured")
        return sqltext.clean(v)

    @field_validator("alter_session")
    @classmethod
    def _alter_session(cls, v: list[str]) -> list[str]:
        out = []
        for s in v:
            s = s.strip().rstrip(";").strip()
            if not s:
                continue
            if not s.upper().startswith("ALTER SESSION ") or ";" in s:
                raise ValueError(f"not a single ALTER SESSION statement: {s[:60]!r}")
            out.append(s)
        return out


def plan_rounds(warmups: int, iterations: int) -> list[tuple[int, Target, bool]]:
    """[(seq, target, warmup)] in execution order."""
    out: list[tuple[int, Target, bool]] = []
    seq = 0
    for r in range(warmups + iterations):
        order = TARGETS if r % 2 == 0 else tuple(reversed(TARGETS))
        for t in order:
            seq += 1
            out.append((seq, t, r < warmups))
    return out


def error_text(exc: BaseException) -> str:
    if isinstance(exc, (oracledb.Error, SourceError)):
        text = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    else:
        text = f"{type(exc).__name__}: {exc}"
    return REDACTOR.text(text)[:2000]


class RunManager:
    def __init__(self, db: Database, targets: TargetRegistry, hub: EventHub):
        self.db, self.targets, self.hub = db, targets, hub
        self._lock = threading.Lock()
        self._active: int | None = None
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.busy = lambda: None          # set by the app: returns a reason when a setup job is running

    @property
    def active(self) -> int | None:
        return self._active

    def start(self, req: RunRequest) -> int:
        if not self.targets.ready:
            raise SourceError("connect both EF and HD first")
        infos = {t: self.targets.info(t) for t in TARGETS}
        recorded = {t: i.model_dump() for t, i in infos.items()}
        for t in TARGETS:      # the init parameters at run time, for History and the Compare finding
            try:
                recorded[t]["parameters"] = params.snapshot(self.targets.get(t).parameters())
            except Exception as exc:  # noqa: BLE001 - a missing grant must not stop the run
                log.warning("could not read init parameters on %s: %s", t.upper(), exc)
        if req.flush_cache and not all(i.access.get("alter_system") for i in infos.values()):
            raise SourceError("buffer cache flush needs ALTER SYSTEM on both EF and HD")
        with self._lock:
            if self._active is not None:
                raise RuntimeError(f"run {self._active} is still running")
            if reason := self.busy():
                raise RuntimeError(reason)
            qid = self.db.query_id(sqltext.sql_hash(req.sql), req.sql)
            run_params = req.model_dump(exclude={"sql", "label"})
            run_id = self.db.create_run(qid, run_params, recorded,
                                        req.label, self.targets.demo)
            self._active = run_id
            self._cancel.clear()
        owner = f"run:{run_id}"
        self.hub.open(owner)
        self._thread = threading.Thread(target=self._run, args=(run_id, req), name=f"run-{run_id}", daemon=True)
        self._thread.start()
        return run_id

    def cancel(self, run_id: int) -> bool:
        if self._active != run_id:
            return False
        self._cancel.set()
        for t in TARGETS:
            src = self.targets.get(t)
            if src is not None:
                src.cancel()
        return True

    def wait(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    # ------------------------------------------------------------------ worker
    def _run(self, run_id: int, req: RunRequest) -> None:
        owner = f"run:{run_id}"
        plan = plan_rounds(req.warmups, req.iterations)
        self.hub.publish(owner, {"type": "run_started", "run_id": run_id, "total": len(plan)})
        status, error = "ok", None
        saved_plans: set[tuple[str, int]] = set()
        try:
            for seq, target, warmup in plan:
                if self._cancel.is_set():
                    status = "cancelled"
                    break
                src = self.targets.get(target)
                if src is None:
                    raise SourceError(f"{target.upper()} was disconnected during the run")
                iid = self.db.start_iteration(run_id, seq, target, warmup)
                self.hub.publish(owner, {"type": "iteration_started", "seq": seq, "target": target, "warmup": warmup})
                spec = IterationSpec(run_id=run_id, seq=seq, sql=req.sql, binds=req.binds,
                                     alter_session=req.alter_session, count_only=req.count_only,
                                     arraysize=req.arraysize, flush_cache=req.flush_cache,
                                     gather_stats=req.gather_stats)
                try:
                    raw = src.run_iteration(spec)
                except Exception as exc:  # noqa: BLE001
                    msg = error_text(exc)
                    self.db.finish_iteration(iid, status="failed", error=msg)
                    self.hub.publish(owner, {"type": "iteration", "seq": seq, "target": target, "warmup": warmup,
                                             "status": "failed", "error": msg})
                    if self._cancel.is_set():
                        status = "cancelled"
                    else:
                        status, error = "failed", f"iteration {seq} on {target.upper()}: {msg}"
                    break
                calib = stats.calibration(raw.calibration)
                delta = stats.measured(raw.calibration[-1], raw.after, calib)
                delta["sqlio"] = {k: v for k, v in raw.cursor.sqlio.items() if v}
                c = raw.cursor
                self.db.finish_iteration(iid, status="ok", elapsed_ms=raw.elapsed_ms, rows=raw.rows, sql_id=c.sql_id,
                                         child_number=c.child_number, plan_hash_value=c.plan_hash_value,
                                         values=delta, calibration=calib)
                if c.plan_hash_value is not None and raw.plan_text and (target, c.plan_hash_value) not in saved_plans:
                    self.db.save_plan(run_id, target, c.plan_hash_value, c.child_number, raw.plan_format or "",
                                      raw.plan_text)
                    saved_plans.add((target, c.plan_hash_value))
                self.hub.publish(owner, {
                    "type": "iteration", "seq": seq, "target": target, "warmup": warmup, "status": "ok",
                    "elapsed_ms": raw.elapsed_ms, "rows": raw.rows, "sql_id": c.sql_id,
                    "plan_hash_value": c.plan_hash_value, "notes": raw.notes,
                    "stats": {n: delta["stat"].get(n, 0.0) for n in LIVE_STATS}})
        except Exception as exc:  # noqa: BLE001
            log.exception("run %s failed", run_id)
            status, error = "failed", error_text(exc)
        finally:
            self.db.finish_run(run_id, status, error)
            with self._lock:
                self._active = None
            self.hub.publish(owner, {"type": "run_finished", "run_id": run_id, "status": status, "error": error})
            log.info("run %s %s%s", run_id, status, f": {error}" if error else "")


def summary(db: Database, run_id: int) -> dict[str, Any]:
    """Per side: elapsed spread and the aggregated deltas of the measured (non-warm-up, ok) iterations."""
    its = [i for i in db.iterations(run_id) if i["status"] == "ok" and not i["warmup"]]
    values = db.iteration_values(run_id)
    out: dict[str, Any] = {}
    for t in TARGETS:
        mine = [i for i in its if i["target"] == t]
        out[t] = {
            "iterations": len(mine),
            "elapsed_ms": stats.summarise(i["elapsed_ms"] for i in mine),
            "plan_hash_values": sorted({i["plan_hash_value"] for i in mine if i["plan_hash_value"] is not None}),
            "values": stats.aggregate([{**values.get(i["id"], {})} for i in mine]),
        }
    return out
