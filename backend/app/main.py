"""FastAPI application factory."""
from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager
from typing import Callable

import oracledb
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .api import compare, connections, runs, setup, status
from .config import FRONTEND_DIST, Settings, load_settings
from .db import Database
from .engine.events import EventHub
from .engine.runner import RunManager
from .engine.setup import SetupManager
from .engine.targets import SourceFactory, TargetRegistry, oracle_factory
from .oracle.source import SourceError
from .redact import REDACTOR

log = logging.getLogger("exacompare")


def create_app(settings: Settings | None = None, source_factory: SourceFactory = oracle_factory,
               on_ready: Callable[[FastAPI], None] | None = None) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.db_path)
        app.state.db = db
        app.state.hub = EventHub(db)
        app.state.runs = RunManager(db, app.state.targets, app.state.hub)
        app.state.setup = SetupManager(db, app.state.targets, app.state.hub,
                                       busy=lambda: f"run {app.state.runs.active} is running"
                                       if app.state.runs.active is not None else None)
        app.state.runs.busy = lambda: (f"setup job {app.state.setup.active} is running"
                                       if app.state.setup.active is not None else None)
        if (n := db.interrupt_running() + db.interrupt_jobs()):
            log.warning("%d run(s) or setup job(s) were left running by a previous process: marked interrupted", n)
        if settings.demo and not app.state.targets.ready:
            app.state.targets.load_demo()
        log.info("ExaCompare %s, data %s", __version__, settings.db_path)
        if on_ready:
            on_ready(app)
        yield
        if app.state.runs.active is not None:
            app.state.runs.cancel(app.state.runs.active)
            app.state.runs.wait(10)
        if app.state.setup.active is not None:
            app.state.setup.cancel(app.state.setup.active)
            app.state.setup.wait(10)
        app.state.targets.disconnect()
        db.close()

    app = FastAPI(title="ExaCompare", version=__version__, lifespan=lifespan, docs_url="/api/docs",
                  openapi_url="/api/openapi.json", redoc_url=None)
    app.state.settings = settings
    app.state.targets = TargetRegistry(settings, source_factory)

    def err(status_code: int, message: str, **extra) -> JSONResponse:
        return JSONResponse(REDACTOR.obj({"error": message, **extra}), status_code=status_code)

    @app.exception_handler(oracledb.Error)
    async def _oracle(_: Request, exc: oracledb.Error):
        # ORA-/DPY- messages are useful to the DBA; they pass through the redactor like everything else
        return err(400, str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__)

    @app.exception_handler(SourceError)
    async def _source(_: Request, exc: SourceError):
        return err(400, str(exc))

    @app.exception_handler(RequestValidationError)
    async def _request_validation(_: Request, exc: RequestValidationError):
        errors = {".".join(str(p) for p in e["loc"][1:]) or "body": e["msg"] for e in exc.errors()}
        return err(422, "validation failed", errors=errors)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        return err(exc.status_code, str(exc.detail))

    @app.exception_handler(Exception)
    async def _internal(_: Request, exc: Exception):
        ref = uuid.uuid4().hex[:8]
        log.exception("internal error ref=%s", ref)
        return err(500, "internal error", ref=ref)

    app.include_router(status.router)
    app.include_router(connections.router)
    app.include_router(runs.router)
    app.include_router(compare.router)
    app.include_router(setup.router)

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        if path.startswith("api/"):
            return JSONResponse({"error": "not found"}, status_code=404)
        dist = FRONTEND_DIST.resolve()
        target = (dist / path).resolve()
        if path and target.is_file() and dist in target.parents:
            return FileResponse(target)
        index = dist / "index.html"
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return JSONResponse({"error": "frontend not built; run `make frontend`"}, status_code=404)

    return app
