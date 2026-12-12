import pytest

from app.engine import sqltext as S


def test_clean():
    assert S.clean("  select 1 from dual;  ") == "select 1 from dual"
    assert S.clean("select 1 from dual\n/\n") == "select 1 from dual"


@pytest.mark.parametrize("sql,ok", [("select 1 from dual", True), (" WITH a AS (select 1 x from dual) select * from a", True),
                                    ("delete from t", False), ("begin null; end;", False)])
def test_is_query(sql, ok):
    assert S.is_query(sql) is ok


def test_prepare_tag_first():
    assert S.prepare("select 1 from dual;", 7, 3) == "/* EXACMP:7:3 */ select 1 from dual"


def test_prepare_count_wrapper():
    assert S.prepare("select * from t", 1, 1, count_only=True) == "/* EXACMP:1:1 */ SELECT COUNT(*) FROM (\nselect * from t\n)"


def test_gather_hint_added():
    assert S.prepare("select * from t", 1, 1, gather_stats=True) == \
        "/* EXACMP:1:1 */ select /*+ GATHER_PLAN_STATISTICS */ * from t"


def test_gather_hint_merged_into_existing():
    assert S.prepare("SELECT /*+ FULL(t) */ * FROM t", 1, 1, gather_stats=True) == \
        "/* EXACMP:1:1 */ SELECT /*+ GATHER_PLAN_STATISTICS FULL(t) */ * FROM t"


def test_hash_ignores_whitespace():
    assert S.sql_hash("select  *\nfrom t;") == S.sql_hash("select * from t")
    assert S.sql_hash("select * from t") != S.sql_hash("select * from u")
