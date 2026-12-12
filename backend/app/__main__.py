"""ExaCompare command line.

python -m app [options]                 start ExaCompare (see --help, and app/config.py for the environment)
python -m app set-login [--user NAME]   create a login for network access, or change its password (default: admin)
python -m app logins                    list logins
python -m app delete-login NAME         remove a login
"""
from __future__ import annotations

import argparse
import getpass
import logging
import os
import sys
import threading
import webbrowser
from pathlib import Path

import uvicorn

from . import __version__
from .auth import check_new_password, check_username, hash_password
from .config import DEFAULT_TIMEOUT_S, load_settings
from .db import Database
from .engine.targets import banner_line
from .main import create_app
from .oracle.source import TARGETS
from .redact import install_log_redaction
from .tls import TlsError, ensure_self_signed, fingerprint, host_names

LOGIN_COMMANDS = ("set-login", "logins", "delete-login")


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


def url(s) -> str:
    shown = host_names()[0] if s.host in ("0.0.0.0", "::") else s.host
    return f"{'https' if s.tls else 'http'}://{shown}:{s.port}/"


def print_banner(app) -> None:
    reg = app.state.targets
    s = app.state.settings
    login = "  (login required)" if s.auth else ""
    print(f"ExaCompare {__version__}  {url(s)}{login}   data: {s.db_path}", flush=True)
    for t in TARGETS:
        info = reg.info(t)
        print("  " + (banner_line(info) if info else f"{t.upper()}: not connected (log in from the browser)"),
              flush=True)


def read_new_password(user: str) -> str:
    if not sys.stdin.isatty():                       # scripted: one line on stdin, never an argument
        return sys.stdin.readline().rstrip("\n")
    pw = getpass.getpass(f"New password for '{user}': ")
    if pw != getpass.getpass("Again: "):
        raise ValueError("the two passwords differ")
    return pw


def login_command(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="python -m app", description="ExaCompare logins for network access")
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("set-login", help="create a login or change its password (asks for it, or reads stdin)")
    sp.add_argument("--user", default="admin")
    sub.add_parser("logins", help="list logins")
    dp = sub.add_parser("delete-login", help="remove a login")
    dp.add_argument("user")
    args = p.parse_args(argv)
    settings = load_settings()
    db = Database(settings.db_path)
    try:
        if args.cmd == "logins":
            rows = db.list_logins()
            print("\n".join(f"{r['username']:<32} changed {r['updated_at']}" for r in rows) or "(no logins)")
            return 0
        if args.cmd == "delete-login":
            ok = db.delete_login(args.user)
            print("Deleted." if ok else f"No login '{args.user}'.")
            return 0 if ok else 1
        try:
            user = check_username(args.user)
            pw = check_new_password(read_new_password(user))
        except ValueError as exc:
            print(f"Not changed: {exc}.", file=sys.stderr)
            return 2
        new = db.set_login(user, hash_password(pw))
        print(f"{'Created' if new else 'Updated'} login '{user}' in {settings.db_path}."
              + ("" if new else " Browsers already logged in stay logged in until the server restarts."))
        return 0
    finally:
        db.close()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in LOGIN_COMMANDS:
        return login_command(argv)
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings().for_host(args.host).with_(port=args.port, timeout_s=args.timeout,
                                     lib_dir=args.lib_dir)
    settings = settings.with_(demo=args.demo or None, thick=args.thick or None)
    if settings.auth:
        db = Database(settings.db_path)
        logins = db.list_logins()
        db.close()
        if not logins:
            print(f"Login is required on {settings.host} but no login exists yet. Create one first, with the same "
                  f"EXACOMPARE_DB:\n  python -m app set-login            (user 'admin')\n"
                  f"Or stay on 127.0.0.1 and use an SSH tunnel:  ssh -N -L {settings.port}:127.0.0.1:{settings.port}"
                  f" user@this-host", file=sys.stderr)
            return 2
    ssl: dict[str, str] = {}
    if settings.tls:
        try:
            cert, key = (settings.tls_cert, settings.tls_key) if settings.tls_cert else \
                ensure_self_signed(settings.tls_dir)
        except TlsError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        ssl = {"ssl_certfile": str(cert), "ssl_keyfile": str(key)}
        logging.getLogger("exacompare").info("HTTPS certificate %s (SHA-256 %s)", cert, fingerprint(cert))
    elif settings.exposed:
        logging.getLogger("exacompare").warning(
            "EXACOMPARE_TLS=off on a network address: only safe behind a reverse proxy that terminates HTTPS")
    if args.pidfile:
        Path(args.pidfile).parent.mkdir(parents=True, exist_ok=True)
        Path(args.pidfile).write_text(f"{os.getpid()}\n")

    def ready(app) -> None:   # after the lifespan's demo load
        print_banner(app)
        if args.open:
            threading.Timer(0.8, webbrowser.open, (url(settings),)).start()

    app = create_app(settings, on_ready=ready)

    config = uvicorn.Config(app, host=settings.host, port=settings.port, log_level="info", access_log=False, **ssl)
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
