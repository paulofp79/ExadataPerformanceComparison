from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import oracledb

from app.config import Settings
from app.main import create_app
from app.oracle.demo_source import DemoSource
from app.oracle.source import ACCESS_CHECKS, ConnectParams, TargetInfo

SECRET = "Sup3r-Secret-Pw!"


class FakeOracleSource:
    """Stands in for OracleSource: no database, but the same probe result shape."""
    mode = "oracle"
    opened: list["FakeOracleSource"] = []

    def __init__(self, target, params: ConnectParams, settings):
        if params.password == "wrong":
            raise oracledb.DatabaseError(f"ORA-01017: invalid username/password; logon denied ({params.password})")
        self.target, self.params, self.closed = target, params, False
        self._demo = DemoSource(target, sleep_scale=0)
        FakeOracleSource.opened.append(self)

    def probe(self) -> TargetInfo:
        return TargetInfo(target=self.target, mode="oracle", user=self.params.user, dsn=self.params.dsn,
                          sysdba=self.params.sysdba, version="19.24.0.0.0", db_name="FAKE", instance="fake1",
                          host="fakehost", rac_instances=2, cells=3, cell_version="23.1.0.0.0",
                          statistics_level="TYPICAL", access={k: True for k in ACCESS_CHECKS})

    def run_iteration(self, spec):
        if "boom" in spec.sql:
            raise oracledb.DatabaseError(f"ORA-00942: table or view does not exist ({self.params.password})")
        return self._demo.run_iteration(spec)

    def run_script(self, statements, on_statement):
        for i, stmt in enumerate(statements):
            if "BOOM" in stmt.upper() and self.target == "hd":
                on_statement(i, "started")
                raise oracledb.DatabaseError(f"ORA-01031: insufficient privileges ({self.params.password})")
        self._demo.run_script(statements, on_statement)

    def segment_info(self, owner, table):
        return self._demo.segment_info(owner, table)

    def parameters(self):
        if self.params.user == "noparams":
            raise oracledb.DatabaseError(f"ORA-00942: table or view does not exist ({self.params.password})")
        return self._demo.parameters()

    def cancel(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


def fake_factory(target, params, settings):
    return FakeOracleSource(target, params, settings)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(db_path=tmp_path / "data" / "exacompare.db", demo_delay=0)


@pytest.fixture
def client(settings):
    FakeOracleSource.opened = []
    with TestClient(create_app(settings, source_factory=fake_factory)) as c:
        yield c


@pytest.fixture
def demo_client(settings):
    with TestClient(create_app(settings.with_(demo=True), source_factory=fake_factory)) as c:
        yield c


def wait_run(client, run_id, timeout=20.0):
    import time
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = client.get(f"/api/runs/{run_id}").json()
        if r["status"] != "running":
            return r
        time.sleep(0.02)
    raise AssertionError("run did not finish")


def wait_job(client, job_id, timeout=20.0):
    import time
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/setup/jobs/{job_id}").json()
        if j["status"] != "running":
            return j
        time.sleep(0.02)
    raise AssertionError("setup job did not finish")


@pytest.fixture(autouse=True)
def _fresh_redactor():
    """The redactor is process-wide; a short password from one test would mask text in the next."""
    from app.redact import REDACTOR
    REDACTOR.clear()
    yield
