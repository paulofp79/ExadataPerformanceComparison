"""exacompare.sh finds what really listens on its port, with or without its PID file."""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "exacompare.sh"
pytestmark = pytest.mark.skipif(not Path("/proc/net/tcp").exists() or not (ROOT / ".venv/bin/python").exists(),
                                reason="needs Linux /proc and the .venv")


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def sh(*args, env=None):
    return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, env=env, timeout=60)


def test_other_program_on_the_port_is_named():
    port = free_port()
    srv = subprocess.Popen([sys.executable, "-c", f"import socket,time; s=socket.socket(); s.bind(('127.0.0.1',{port})); "
                            "s.listen(); time.sleep(60)"])
    try:
        time.sleep(0.5)
        r = sh("start", str(port))
        assert r.returncode == 1 and f"pid {srv.pid}" in r.stdout and "socket" in r.stdout
        assert f"pid {srv.pid}" in sh("status", str(port)).stdout
        assert "not running" in sh("stop", str(port)).stdout and srv.poll() is None      # never kills a stranger
    finally:
        srv.kill()


def test_exacompare_without_pid_file_is_found_and_stopped(tmp_path):
    port = free_port()
    env = {**os.environ, "EXACOMPARE_DB": str(tmp_path / "x.db")}
    app = subprocess.Popen([str(ROOT / ".venv/bin/python"), "-m", "app", "--port", str(port), "--demo"],
                           cwd=ROOT / "backend", env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(40):
            if socket.socket().connect_ex(("127.0.0.1", port)) == 0:
                break
            time.sleep(0.25)
        st = sh("status", str(port), env=env)
        assert st.returncode == 0 and f"pid {app.pid}" in st.stdout and "PID file was missing" in st.stdout
        assert "already running" in sh("start", str(port), env=env).stdout
        assert "stopped" in sh("stop", str(port), env=env).stdout
        app.wait(15)
        assert sh("status", str(port), env=env).returncode == 3
    finally:
        if app.poll() is None:
            app.kill()
        (ROOT / "run" / f"exacompare_{port}.log").unlink(missing_ok=True)
