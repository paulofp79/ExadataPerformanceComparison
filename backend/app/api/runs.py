"""Test runs: start, follow live (SSE), cancel, read back."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response

from ..engine.runner import LIVE_STATS, RunRequest, summary
from ..oracle.source import SourceError
from .sse import event_stream

router = APIRouter(prefix="/api")


def _run_or_404(request: Request, run_id: int) -> dict:
    run = request.app.state.db.get_run(run_id)
    if run is None:
        raise HTTPException(404, f"no run {run_id}")
    return run


@router.post("/runs", status_code=201)
def start_run(req: RunRequest, request: Request):
    try:
        run_id = request.app.state.runs.start(req)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    except SourceError:
        raise
    return {"id": run_id}


@router.get("/runs")
def list_runs(request: Request, limit: int = 200):
    runs = request.app.state.db.list_runs(min(max(limit, 1), 1000))
    return {"runs": runs, "active": request.app.state.runs.active}


@router.get("/runs/{run_id}")
def get_run(run_id: int, request: Request):
    run = _run_or_404(request, run_id)
    db = request.app.state.db
    values = db.iteration_values(run_id)
    its = [{**i, "stats": {n: values.get(i["id"], {}).get("stat", {}).get(n, 0.0) for n in LIVE_STATS}}
           for i in db.iterations(run_id)]
    return {**run, "iterations": its, "summary": summary(db, run_id)}


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: int, request: Request):
    _run_or_404(request, run_id)
    return {"cancelling": request.app.state.runs.cancel(run_id)}


@router.delete("/runs/{run_id}", status_code=204)
def delete_run(run_id: int, request: Request):
    if request.app.state.runs.active == run_id:
        raise HTTPException(409, "cancel the run before deleting it")
    if not request.app.state.db.delete_run(run_id):
        raise HTTPException(404, f"no run {run_id}")
    return Response(status_code=204)


@router.get("/runs/{run_id}/plans")
def plans(run_id: int, request: Request):
    _run_or_404(request, run_id)
    return {"plans": request.app.state.db.plans(run_id)}


@router.get("/runs/{run_id}/events")
async def run_events(run_id: int, request: Request):
    """SSE: every event of the run, from Last-Event-ID (or ?after=) on, until run_finished."""
    _run_or_404(request, run_id)

    def still_running() -> bool:
        run = request.app.state.db.get_run(run_id)
        return run is not None and run["status"] == "running"
    return event_stream(request, f"run:{run_id}", still_running)
