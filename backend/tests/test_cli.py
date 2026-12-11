import pytest

from app.__main__ import main, parse_args


def test_defaults():
    a = parse_args([])
    assert not a.demo and a.port is None


def test_lib_dir_needs_thick():
    with pytest.raises(SystemExit):
        parse_args(["--lib-dir", "/opt/ic"])


def test_settings_env(monkeypatch, tmp_path):
    from app.config import load_settings
    monkeypatch.setenv("EXACOMPARE_DB", str(tmp_path / "a.db"))
    monkeypatch.setenv("EXACOMPARE_PORT", "9000")
    s = load_settings()
    assert s.port == 9000 and s.db_path == tmp_path / "a.db" and not s.exposed
    monkeypatch.setenv("EXACOMPARE_PORT", "x")
    with pytest.raises(SystemExit):
        load_settings()
