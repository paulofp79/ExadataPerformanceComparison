"""The demo source and the Oracle source must return the same shapes."""
from app.oracle import sql as Q
from app.oracle.demo_source import DemoSource
from app.oracle.oracle_source import OracleSource
from app.oracle.source import ACCESS_CHECKS, ConnectParams, TargetInfo

CELL_XML = "<cli-output><cell><name>c1</name><makeModel>Oracle Corporation ORACLE SERVER X10-2L_EXTREME_FLASH</makeModel><releaseVersion>24.1.6.0.0.241010</releaseVersion></cell></cli-output>"


def canned_oracle(target="ef", denied=()):
    src = OracleSource(target, ConnectParams(dsn="h:1521/s", user="EXACMP", password="x"), connect=False)
    src.version = "19.25.0.0.0"
    answers = {
        Q.IDENTITY: [{"db_name": "EFDB", "instance": "efdb1", "host": "db01"}],
        Q.RAC_INSTANCES: [{"n": 2}], Q.CELL_COUNT: [{"n": 3}],
        Q.CELL_CONFIG: [{"confval": CELL_XML}] * 3, Q.STATISTICS_LEVEL: [{"value": "TYPICAL"}],
        Q.ALTER_SYSTEM_PRIV: [{"n": 0}], Q.XPLAN_PROBE: [{"plan_table_output": "SQL_ID abc"}],
        **{v: [{"1": 1}] for v in Q.VIEW_PROBES.values()},
    }

    def _query(sql, binds=None, action="query"):
        import oracledb
        if sql in denied:
            raise oracledb.DatabaseError("ORA-00942: table or view does not exist")
        return answers[sql]
    src._query = _query
    return src


def shape(info: TargetInfo):
    return {k: type(v).__name__ for k, v in info.model_dump().items() if v is not None}


def test_probe_shapes_match():
    o, d = canned_oracle().probe(), DemoSource("ef").probe()
    assert set(o.model_dump()) == set(d.model_dump())
    assert list(o.access) == list(d.access) == list(ACCESS_CHECKS)
    assert shape(o) == shape(d)


def test_oracle_probe_values():
    i = canned_oracle().probe()
    assert (i.rac_instances, i.cells, i.cell_version) == (2, 3, "24.1.6.0.0.241010")
    assert i.cell_model.endswith("EXTREME_FLASH")
    assert i.access["alter_system"] is False and i.access_level == "full"
    assert any("statistics_level" in w for w in i.warnings)


def test_oracle_probe_missing_views():
    i = canned_oracle(denied=(Q.VIEW_PROBES["v$cell"], Q.VIEW_PROBES["v$sql"])).probe()
    assert i.access["v$sql"] is False and i.cells == 0 and i.access_level == "partial"
    assert any("v$sql" in w for w in i.warnings)


def test_demo_profiles_differ_where_exadata_differs():
    from app.oracle.demo_source import PROFILES
    assert PROFILES["ef"].single_block_ms[1] < 1 <= PROFILES["hd"].single_block_ms[0]
    assert PROFILES["ef"].flash_hit > PROFILES["hd"].flash_hit


def test_cell_versions_and_xplan_check():
    assert Q.cell_versions([CELL_XML, None, "<x/>"]) == "24.1.6.0.0.241010"
    assert Q.cell_versions([]) is None
    assert not Q.xplan_ok(["User has no SELECT privilege on V$SQL_PLAN"])
