import pytest

from app.oracle.dsn import dsn_kind, normalise_user, split_login


@pytest.mark.parametrize("dsn,kind", [
    ("exa01-scan:1521/sales_svc", "easy"),
    ("exa01-scan/sales_svc", "easy"),
    ("//exa01-scan.example.com:1521/sales.example.com", "easy"),
    ("SALES_EF", "alias"),
    ("(DESCRIPTION=(ADDRESS=(PROTOCOL=TCP)(HOST=h)(PORT=1521))(CONNECT_DATA=(SERVICE_NAME=s)))", "descriptor"),
    ("(DESCRIPTION=(ADDRESS=", "invalid"),
    ("bad dsn with spaces", "invalid"),
])
def test_dsn_kind(dsn, kind):
    assert dsn_kind(dsn) == kind


def test_split_user_at_dsn_in_connect_box():
    l = split_login("", "scott@exa01-scan:1521/svc")
    assert (l.user, l.dsn, l.password) == ("scott", "exa01-scan:1521/svc", None)


def test_split_user_password_at_dsn():
    l = split_login("", "scott/tiger@SALES")
    assert (l.user, l.dsn, l.password) == ("scott", "SALES", "tiger")


def test_split_in_user_box_when_dsn_empty():
    l = split_login("scott@exa01/svc", "")
    assert (l.user, l.dsn) == ("scott", "exa01/svc")


def test_typed_user_wins_over_pasted_one():
    assert split_login("system", "scott@exa01/svc").user == "system"


def test_descriptor_never_split():
    d = "(DESCRIPTION=(ADDRESS=(HOST=a@b)))"
    assert split_login("u", d).dsn == d


def test_normalise_user():
    assert normalise_user("scott") == "SCOTT"
    assert normalise_user('"MixedCase"') == '"MixedCase"'
