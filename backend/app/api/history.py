"""History: queries and their trend, CSV and zip export."""
from __future__ import annotations

import re
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..engine.history import run_csv, trend, zip_runs

router = APIRouter(prefix="/api")
MAX_EXPORT = 200


@router.get("/queries")
def list_queries(request: Request):
    return {"queries": request.app.state.db.list_queries()}


@router.get("/queries/{query_id}/trend")
def query_trend(query_id: int, request: Request):
    out = trend(request.app.state.db, query_id)
    if out is None:
        raise HTTPException(404, "query not found")
    return out


class QueryName(BaseModel):
    name: str | None = Field(default=None, max_length=80)


@router.patch("/queries/{query_id}")
def name_query(query_id: int, body: QueryName, request: Request):
    name = (body.name or "").strip() or None
    if not request.app.state.db.name_query(query_id, name):
        raise HTTPException(404, "query not found")
    return {"id": query_id, "name": name}


def _download(content: bytes | str, filename: str, media: str) -> Response:
    return Response(content, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/runs/{run_id}/export.csv")
def export_run(run_id: int, request: Request):
    db = request.app.state.db
    if db.get_run(run_id) is None:
        raise HTTPException(404, "run not found")
    return _download(run_csv(db, run_id), f"exacompare_run_{run_id}.csv", "text/csv; charset=utf-8")


@router.get("/export.zip")
def export_zip(ids: str, request: Request):
    if not re.fullmatch(r"\d+(,\d+)*", ids or ""):
        raise HTTPException(422, "ids must be a comma-separated list of run ids")
    run_ids = list(dict.fromkeys(int(i) for i in ids.split(",")))
    if len(run_ids) > MAX_EXPORT:
        raise HTTPException(422, f"export at most {MAX_EXPORT} runs at a time")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return _download(zip_runs(request.app.state.db, run_ids), f"exacompare_{stamp}.zip", "application/zip")
