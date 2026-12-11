from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import oracledb

from app.config import Settings
from app.main import create_app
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
        FakeOracleSource.opened.append(self)

    def probe(self) -> TargetInfo:
        return TargetInfo(target=self.target, mode="oracle", user=self.params.user, dsn=self.params.dsn,
                          sysdba=self.params.sysdba, version="19.24.0.0.0", db_name="FAKE", instance="fake1",
                          host="fakehost", rac_instances=2, cells=3, cell_version="23.1.0.0.0",
                          statistics_level="TYPICAL", access={k: True for k in ACCESS_CHECKS})

    def close(self) -> None:
        self.closed = True


def fake_factory(target, params, settings):
    return FakeOracleSource(target, params, settings)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(db_path=tmp_path / "data" / "exacompare.db")


@pytest.fixture
def client(settings):
    FakeOracleSource.opened = []
    with TestClient(create_app(settings, source_factory=fake_factory)) as c:
        yield c


@pytest.fixture
def demo_client(settings):
    with TestClient(create_app(settings.with_(demo=True), source_factory=fake_factory)) as c:
        yield c
