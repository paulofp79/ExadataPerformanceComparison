"""Setup: generate the test-table DDL, run it on EF / HD / both with live progress, check segments."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..engine.setup import SetupOptions, SetupRequest, generate_ddl, split_script
from ..oracle.source import TARGETS
from .sse import event_stream

router = APIRouter(prefix="/api/setup")


@router.post("/ddl")
def ddl(options: SetupOptions):
    text = generate_ddl(options)
    return {"ddl": text, "statements": len(split_script(text))}


@router.post("/jobs", status_code=201)
def start(req: SetupRequest, request: Request):
    try:
        return {"id": request.app.state.setup.start(req)}
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/jobs")
def jobs(request: Request):
    return {"jobs": request.app.state.db.list_jobs(), "active": request.app.state.setup.active}


def _job_or_404(request: Request, job_id: int) -> dict:
    job = request.app.state.db.get_job(job_id)
    if job is None:
        raise HTTPException(404, f"no setup job {job_id}")
    return job


@router.get("/jobs/{job_id}")
def job(job_id: int, request: Request):
    return _job_or_404(request, job_id)


@router.post("/jobs/{job_id}/cancel")
def cancel(job_id: int, request: Request):
    _job_or_404(request, job_id)
    return {"cancelling": request.app.state.setup.cancel(job_id)}


@router.get("/jobs/{job_id}/events")
async def events(job_id: int, request: Request):
    _job_or_404(request, job_id)

    def still_running() -> bool:
        j = request.app.state.db.get_job(job_id)
        return j is not None and j["status"] == "running"
    return event_stream(request, f"job:{job_id}", still_running)


@router.get("/segments")
def segments(request: Request, owner: str, table: str):
    """Segment bytes and blocks of the test table and its indexes, per connected side."""
    reg = request.app.state.targets
    out = {}
    for t in TARGETS:
        src = reg.get(t)
        if src is not None:
            out[t] = src.segment_info(owner.upper(), table.upper()).model_dump()
    return {"segments": out}
