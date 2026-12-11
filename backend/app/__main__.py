"""python -m app [options]      start ExaCompare (see --help, and app/config.py for the environment)"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import webbrowser
from pathlib import Path

import uvicorn

from . import __version__
from .config import DEFAULT_TIMEOUT_S, load_settings
from .engine.targets import banner_line
from .main import create_app
from .oracle.source import TARGETS
from .redact import install_log_redaction


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m app", description=f"ExaCompare {__version__}: compare the same "
                                "SQL on an all-flash (EF) and a hard-disk (HD) Exadata")
    p.add_argument("--host", help="bind address (default 127.0.0.1, or EXACOMPARE_HOST)")
    p.add_argument("--port", type=int, help="port (default 8050, or EXACOMPARE_PORT)")
    p.add_argument("--demo", action="store_true", help="start with synthetic EF and HD data, no database needed")
    p.add_argument("--open", action="store_true", help="open the browser once the server is up")
    p.add_argument("--thick", action="store_true", help="use Oracle Instant Client (thick mode) instead of thin")
    p.add_argument("--lib-dir", help="Instant Client directory for --thick (default: system library path)")
    p.add_argument("--timeout", type=int, metavar="SECONDS",
                   help=f"call timeout per Oracle round trip (default {DEFAULT_TIMEOUT_S})")
    p.add_argument("--pidfile", help="write the server's pid here (used by exacompare.sh)")
    args = p.parse_args(argv)
    if args.port is not None and not 1 <= args.port <= 65535:
        p.error("--port must be 1-65535")
    if args.timeout is not None and args.timeout < 1:
        p.error("--timeout must be at least 1 second")
    if args.lib_dir and not args.thick:
        p.error("--lib-dir needs --thick")
    return args


def print_banner(app) -> None:
    reg = app.state.targets
    s = app.state.settings
    print(f"ExaCompare {__version__}  http://{s.host}:{s.port}/   data: {s.db_path}", flush=True)
    for t in TARGETS:
        info = reg.info(t)
        print("  " + (banner_line(info) if info else f"{t.upper()}: not connected (log in from the browser)"),
              flush=True)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings().with_(host=args.host, port=args.port, timeout_s=args.timeout,
                                     lib_dir=args.lib_dir)
    settings = settings.with_(demo=args.demo or None, thick=args.thick or None)
    if settings.exposed:
        # Login and HTTPS for network binds arrive in milestone 5; until then only loopback is served.
        print(f"Refusing to listen on {settings.host}: network access (login + HTTPS) is not available yet.\n"
              f"Listen on 127.0.0.1 and use an SSH tunnel:  ssh -N -L {settings.port}:127.0.0.1:{settings.port} "
              f"user@this-host", file=sys.stderr)
        return 2
    if args.pidfile:
        Path(args.pidfile).parent.mkdir(parents=True, exist_ok=True)
        Path(args.pidfile).write_text(f"{os.getpid()}\n")

    def ready(app) -> None:   # after the lifespan's demo load
        print_banner(app)
        if args.open:
            threading.Timer(0.8, webbrowser.open, (f"http://{settings.host}:{settings.port}/",)).start()

    app = create_app(settings, on_ready=ready)

    config = uvicorn.Config(app, host=settings.host, port=settings.port, log_level="info", access_log=False)
    server = uvicorn.Server(config)
    install_log_redaction()
    try:
        server.run()
    finally:
        if args.pidfile:
            try:
                Path(args.pidfile).unlink()
            except OSError:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
