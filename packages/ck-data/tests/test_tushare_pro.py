"""Tushare Pro source plugin tests."""

from ck_data.sources.registry import get_source, list_sources


def test_tushare_pro_registered():
    names = [row["name"] for row in list_sources()]
    assert "tushare_pro" in names


def test_tushare_doctor_without_token(monkeypatch):
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)
    src = get_source("tushare_pro")
    ok, msg = src.doctor()
    assert not ok
    assert "TUSHARE_TOKEN" in msg


def test_tushare_doctor_with_token(monkeypatch):
    monkeypatch.setenv("TUSHARE_TOKEN", "test-token")
    src = get_source("tushare_pro")
    ok, msg = src.doctor()
    assert ok
