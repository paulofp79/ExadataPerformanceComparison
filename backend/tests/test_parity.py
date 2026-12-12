"""The demo source and the Oracle source must return the same shapes."""
from app.oracle import sql as Q
from app.oracle.demo_source import DemoSource
from app.oracle.oracle_source import OracleSource
from app.oracle.source import ACCESS_CHECKS, ConnectParams, TargetInfo  # noqa: I001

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


# ---------------------------------------------------------------------------------------------------
# run_iteration: OracleSource against a scripted fake connection vs DemoSource
# ---------------------------------------------------------------------------------------------------
class FakeCursor:
    def __init__(self, conn):
        self.conn, self.description, self._rows, self.arraysize, self.prefetchrows = conn, None, [], 100, 2
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def execute(self, sql, binds=None):
        self.conn.log.append((sql, binds))
        if sql == Q.SNAPSHOT:
            self.conn.gets += 6
            self._rows = [("stat", "consistent gets", self.conn.gets), ("time", "DB time", self.conn.gets * 100),
                          ("event_waits", "cell single block physical read", self.conn.reads),
                          ("event_us", "cell single block physical read", self.conn.reads * 300)]
            self.description = [("KIND",), ("NAME",), ("VALUE",)]
        elif sql.startswith("/* EXACMP:"):
            self.conn.gets += 1000
            self.conn.reads += 50
            self._rows = [(42,)] if "SELECT COUNT(*) FROM (" in sql else [(i,) for i in range(1234)]
            self.description = [("C1",)]
        elif sql == Q.CURSOR:
            self.description = [(c.upper(),) for c in ("sql_id", "child_number", "plan_hash_value", *Q.SQLIO_COLUMNS)]
            self._rows = [("abcd1234efgh5", 0, 987654, *[1.0] * len(Q.SQLIO_COLUMNS))]
        elif sql == Q.PLAN:
            self.description = [("PLAN_TABLE_OUTPUT",)]
            self._rows = [("Plan hash value: 987654",), ("| 0 | SELECT STATEMENT |",)]
        else:      # ALTER SESSION / flush
            self.description, self._rows = None, []

    def __iter__(self):
        rows, self._rows = self._rows, []
        return iter(rows)

    def fetchmany(self, n):
        out, self._rows = self._rows[:n], self._rows[n:]
        return out

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None


class FakeConn:
    def __init__(self):
        self.log, self.gets, self.reads, self.closed = [], 0, 0, False

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.log.append(("<conn.commit>", None))

    def close(self):
        self.closed = True


def test_run_iteration_shapes_match(monkeypatch):
    import oracledb

    from app.engine import stats
    from app.oracle.source import IterationSpec
    conn = FakeConn()
    monkeypatch.setattr(oracledb, "connect", lambda **kw: conn)
    src = canned_oracle()
    spec = IterationSpec(run_id=5, seq=2, sql="select * from t where c1 = :b1", arraysize=100,
                         alter_session=["ALTER SESSION SET cell_offload_processing = TRUE"],
                         binds=[{"name": "b1", "type": "number", "value": "7"}])
    o = src.run_iteration(spec)
    d = DemoSource("ef", sleep_scale=0).run_iteration(spec)
    assert set(o.model_dump()) == set(d.model_dump())
    assert set(o.cursor.sqlio) == set(d.cursor.sqlio) == set(Q.SQLIO_COLUMNS)
    assert len(o.calibration) == len(d.calibration) == Q.CALIBRATION_SNAPSHOTS
    for raw in (o, d):
        assert set(raw.after) == set(stats.KINDS)
    # Oracle side: all in one session, in order, tagged, with binds, then closed
    sent = [s for s, _ in conn.log]
    assert sent[0].startswith("ALTER SESSION")
    tagged = [x for x in conn.log if x[0].startswith("/* EXACMP:5:2 */")]
    assert tagged == [("/* EXACMP:5:2 */ select * from t where c1 = :b1", {"b1": 7})]
    assert o.rows == 1234 and o.cursor.sql_id == "abcd1234efgh5" and conn.closed
    delta = stats.measured(o.calibration[-1], o.after, stats.calibration(o.calibration))
    assert delta["stat"]["consistent gets"] == 1000            # the snapshot's own 6 gets are gone
    assert delta["event_waits"]["cell single block physical read"] == 50
    assert ("/* EXACMP:5:2 */%" in str(conn.log)) and o.plan_format == "TYPICAL"


def test_run_iteration_count_only(monkeypatch):
    import oracledb

    from app.oracle.source import IterationSpec
    conn = FakeConn()
    monkeypatch.setattr(oracledb, "connect", lambda **kw: conn)
    o = canned_oracle().run_iteration(IterationSpec(run_id=1, seq=1, sql="select * from t", count_only=True))
    assert any(s.startswith("/* EXACMP:1:1 */ SELECT COUNT(*) FROM (") for s, _ in conn.log)
    assert o.rows == 42    # the count, not the number of rows fetched



def test_setup_shapes_match(monkeypatch):
    import oracledb

    from app.engine.setup import SetupOptions, generate_ddl, split_script
    conn = FakeConn()
    monkeypatch.setattr(oracledb, "connect", lambda **kw: conn)
    stmts = split_script(generate_ddl(SetupOptions(rows=5000)))
    seen_o, seen_d = [], []
    o = canned_oracle()
    o.run_script(stmts, lambda i, phase, *a: seen_o.append((i, phase)) or True)
    d = DemoSource("ef", sleep_scale=0)
    d.run_script(stmts, lambda i, phase, *a: seen_d.append((i, phase)) or True)
    assert seen_o == seen_d and len(seen_o) == 2 * len(stmts)
    assert [x for x, _ in conn.log] == [*stmts, "<conn.commit>"] and conn.closed

    answers = {Q.TABLE_INFO: [{"num_rows": 5000, "last_analyzed": "2026-12-11 10:00:00", "compression": "DISABLED",
                               "compress_for": None, "cell_flash_cache": "DEFAULT"}],
               Q.SEGMENTS_DBA: [{"segment_name": "T_EXACMP", "segment_type": "TABLE", "bytes": 8 * 8192 * 20,
                                 "blocks": 160},
                                {"segment_name": "T_EXACMP_IX1", "segment_type": "INDEX", "bytes": 8 * 8192, "blocks": 8}]}
    o._query = lambda sql, binds=None, action="q": answers[sql]
    so, sd = o.segment_info("EXACMP", "T_EXACMP"), d.segment_info("EXACMP", "T_EXACMP")
    assert set(so.model_dump()) == set(sd.model_dump())
    assert (so.table_blocks, so.total_blocks, so.num_rows) == (160, 168, 5000)
    assert [x.type for x in so.segments] == [x.type for x in sd.segments] == ["TABLE", "INDEX"]


def test_run_script_stops_on_cancel(monkeypatch):
    import oracledb
    import pytest

    from app.oracle.source import SourceError
    conn = FakeConn()
    monkeypatch.setattr(oracledb, "connect", lambda **kw: conn)
    with pytest.raises(SourceError, match="cancelled"):
        canned_oracle().run_script(["CREATE TABLE a (x NUMBER)", "CREATE TABLE b (x NUMBER)"],
                                   lambda i, phase, *a: not (i == 0 and phase == "done"))
    assert [x for x, _ in conn.log] == ["CREATE TABLE a (x NUMBER)"] and conn.closed


def test_probe_reports_v_cell_config_separately():
    info = canned_oracle(denied=(Q.VIEW_PROBES["v$cell_config"], Q.CELL_CONFIG)).probe()
    assert info.access["v$cell"] and not info.access["v$cell_config"]
    assert info.cells == 3 and info.cell_version is None and info.cell_model is None
    assert any("V$CELL_CONFIG" in w for w in info.warnings)
    assert info.access_level == "full"          # the measurement itself does not need it
    assert DemoSource("ef").probe().access["v$cell_config"]


def test_parameters_shape_matches():
    from app.oracle.oracle_source import parameters_from
    rows = [{"name": "cpu_count", "value": "48", "display_value": "48", "isdefault": "FALSE"},
            {"name": "sga_max_size", "value": str(64 * 1024 ** 3), "display_value": "64G", "isdefault": "FALSE"},
            {"name": "_serial_direct_read", "value": "always", "display_value": "always", "isdefault": "FALSE"}]
    src = canned_oracle()
    src._query = lambda sql, binds=None, action="query": rows if sql == Q.PARAMETERS else []
    o, d = src.parameters(), DemoSource("ef").parameters()
    assert [p.name for p in o] == ["sga_max_size", "cpu_count", "_serial_direct_read"]      # PARAMETER_NAMES order
    assert o[0].display == "64G" and o[0].is_default is False
    assert set(o[0].model_dump()) == set(d[0].model_dump())
    names = [p.name for p in d]
    assert names == [n for n in Q.PARAMETER_NAMES if n in names]
    assert "FROM v$parameter" in Q.PARAMETERS and "'cpu_count'" in Q.PARAMETERS
