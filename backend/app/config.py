"""Process-wide settings, read once from the environment and the command line.

EXACOMPARE_DB          SQLite file (default ~/.exacompare/exacompare.db)
EXACOMPARE_HOST        bind address (default 127.0.0.1). Any other address turns on login and HTTPS.
EXACOMPARE_PORT        default 8050
EXACOMPARE_AUTH        on: require login even on 127.0.0.1 (default: only on a network address)
EXACOMPARE_TLS         auto (default: HTTPS on a network address), on, or off (only behind a reverse proxy
                       that terminates HTTPS)
EXACOMPARE_TLS_CERT / EXACOMPARE_TLS_KEY   your own certificate and key (PEM); otherwise a self-signed one is
                       generated once in <data dir>/tls/
EXACOMPARE_HOME        installation directory holding frontend/dist (default: this source checkout)
"""
from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass, replace
from pathlib import Path

REPO_ROOT = Path(os.environ.get("EXACOMPARE_HOME") or Path(__file__).resolve().parents[2]).resolve()
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"
DEFAULT_PORT = 8050
DEFAULT_TIMEOUT_S = 600


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@dataclass(frozen=True)
class Settings:
    db_path: Path = Path.home() / ".exacompare" / "exacompare.db"
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT
    demo: bool = False                 # load the demo source for both targets at startup
    thick: bool = False                # python-oracledb thick mode (Oracle Instant Client)
    lib_dir: str | None = None
    timeout_s: int = DEFAULT_TIMEOUT_S  # call_timeout for every Oracle round trip
    auth: bool = False                 # login required for the API
    tls: bool = False                  # serve HTTPS
    secure_cookies: bool = False
    tls_cert: Path | None = None
    tls_key: Path | None = None
    demo_delay: float = 1.0           # scale of the pause per demo iteration (0 in tests)
    _tls_auto: bool = True             # EXACOMPARE_TLS=auto: HTTPS whenever the bind is not loopback

    @property
    def exposed(self) -> bool:
        """Listening on a network address: login and HTTPS are required."""
        return not is_loopback(self.host)

    @property
    def data_dir(self) -> Path:
        return self.db_path.parent

    @property
    def tls_dir(self) -> Path:
        return self.data_dir / "tls"

    def for_host(self, host: str | None) -> "Settings":
        """Apply a --host from the command line: a network address turns on login and (in auto mode) HTTPS."""
        s = self.with_(host=host)
        exposed = s.exposed
        return replace(s, auth=s.auth or exposed, tls=s.tls or (s._tls_auto and exposed),
                       secure_cookies=s.secure_cookies or exposed or s.tls)


    def with_(self, **kw) -> "Settings":
        return replace(self, **{k: v for k, v in kw.items() if v is not None})


def _int_env(name: str, default: int, lo: int, hi: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    if not raw.isdigit() or not lo <= int(raw) <= hi:
        raise SystemExit(f"{name} must be a number from {lo} to {hi}, not {raw!r}")
    return int(raw)


def load_settings() -> Settings:
    cert, key = os.environ.get("EXACOMPARE_TLS_CERT"), os.environ.get("EXACOMPARE_TLS_KEY")
    if bool(cert) != bool(key):
        raise SystemExit("Set both EXACOMPARE_TLS_CERT and EXACOMPARE_TLS_KEY, or neither.")
    db = os.environ.get("EXACOMPARE_DB")
    tls_mode = os.environ.get("EXACOMPARE_TLS", "auto").strip().lower() or "auto"
    if tls_mode not in ("auto", "on", "off"):
        raise SystemExit(f"EXACOMPARE_TLS must be auto, on or off, not {tls_mode!r}")
    auth = os.environ.get("EXACOMPARE_AUTH", "").strip().lower() in ("1", "on", "true", "yes")
    base = Settings(
        db_path=Path(db).expanduser() if db else Settings.db_path,
        host=os.environ.get("EXACOMPARE_HOST", "127.0.0.1").strip() or "127.0.0.1",
        port=_int_env("EXACOMPARE_PORT", DEFAULT_PORT, 1, 65535),
        tls_cert=Path(cert) if cert else None,
        tls_key=Path(key) if key else None,
        auth=auth,
        tls=tls_mode == "on" or bool(cert) and tls_mode != "off",
        _tls_auto=tls_mode == "auto",
    )
    return base.for_host(None)
