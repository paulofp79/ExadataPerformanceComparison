"""Connections: test, connect, disconnect, demo data, and the recent-connection chips."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from ..oracle.dsn import dsn_kind, split_login
from ..oracle.source import TARGETS, ConnectParams, Target

router = APIRouter(prefix="/api")


def _target(t: str) -> Target:
    if t not in TARGETS:
        raise HTTPException(404, f"unknown target {t!r}; use ef or hd")
    return t  # type: ignore[return-value]


def _clean(params: ConnectParams) -> ConnectParams:
    """Split user@dsn (or user/password@dsn) and check the connect string's shape."""
    login = split_login(params.user, params.dsn)
    if not login.user:
        raise HTTPException(422, "user is required (or paste user@connect-string)")
    if dsn_kind(login.dsn) == "invalid":
        raise HTTPException(422, "connect string must be host:port/service, a TNS alias or a full descriptor")
    return params.model_copy(update={"user": login.user, "dsn": login.dsn,
                                     "password": login.password or params.password})


def _info_json(info) -> dict[str, Any]:
    return {**info.model_dump(), "access_level": info.access_level}


@router.post("/connections/{target}/test")
def test_connection(target: str, params: ConnectParams, request: Request):
    t = _target(target)
    info = request.app.state.targets.test(t, _clean(params))
    return _info_json(info)


@router.post("/connections/{target}")
def connect(target: str, params: ConnectParams, request: Request):
    t = _target(target)
    _stop_active_run(request)
    p = _clean(params)
    info = request.app.state.targets.connect(t, p)
    if p.remember:
        request.app.state.db.save_connection(target=t, label=p.label, dsn=p.dsn, username=p.user, sysdba=p.sysdba,
                                             config_dir=p.config_dir, wallet_location=p.config_dir)
    return _info_json(info)


def _stop_active_run(request: Request) -> None:
    """Disconnecting under a running test or setup job would break it: cancel it first."""
    for mgr in (request.app.state.runs, request.app.state.setup):
        if mgr.active is not None:
            mgr.cancel(mgr.active)
            mgr.wait(15)


@router.delete("/connections/{target}", status_code=204)
def disconnect_one(target: str, request: Request):
    t = _target(target)
    _stop_active_run(request)
    request.app.state.targets.disconnect(t)
    return Response(status_code=204)


@router.delete("/connections", status_code=204)
def disconnect_all(request: Request):
    _stop_active_run(request)
    request.app.state.targets.disconnect()
    return Response(status_code=204)


@router.post("/demo")
def open_demo(request: Request):
    _stop_active_run(request)
    infos = request.app.state.targets.load_demo()
    return {"targets": {i.target: _info_json(i) for i in infos}}


@router.get("/connections/saved")
def saved(request: Request, target: str | None = None):
    if target is not None:
        _target(target)
    return {"connections": request.app.state.db.list_connections(target, limit=30)}


@router.delete("/connections/saved/{cid}", status_code=204)
def delete_saved(cid: int, request: Request):
    if not request.app.state.db.delete_connection(cid):
        raise HTTPException(404, "no such saved connection")
    return Response(status_code=204)
