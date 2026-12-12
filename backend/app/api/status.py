"""Liveness and what is connected."""
from __future__ import annotations

from fastapi import APIRouter, Request

from .. import __version__
from ..oracle.source import TARGET_LABEL, TARGETS

router = APIRouter(prefix="/api")


@router.get("/health")
def health():
    return {"ok": True, "app": "exacompare", "version": __version__}


@router.get("/status")
def status(request: Request):
    reg = request.app.state.targets
    targets = {}
    for t in TARGETS:
        info = reg.info(t)
        targets[t] = {"label": TARGET_LABEL[t], "connected": info is not None,
                      "info": ({**info.model_dump(), "access_level": info.access_level} if info else None)}
    return {"version": __version__, "demo": reg.demo, "ready": reg.ready, "targets": targets}
