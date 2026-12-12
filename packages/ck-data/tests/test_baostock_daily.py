"""Tests for in-process Baostock daily fetch."""
from __future__ import annotations

from unittest.mock import patch

import pandas as pd
import pytest

from ck_data.sources.baostock_daily import (
    is_permanent_fail,
    is_session_error,
    parse_daily_row,
    run_daily_fetch,
)


def test_parse_daily_row_includes_valuation():
    row = [
        "2026-06-12",
        "10",
        "11",
        "9",
        "10.5",
        "10",
        "1000",
        "10000",
        "0.1",
        "1",
        "0.5",
        "12.3",
        "1.2",
        "2.3",
        "1.0",
    ]
    parsed = parse_daily_row("600519.SH", row)
    assert parsed is not None
    assert parsed["pe_ttm"] == pytest.approx(12.3)
    assert parsed["pb_mrq"] == pytest.approx(1.2)
    assert parsed["ps_ttm"] == pytest.approx(2.3)


def test_is_permanent_fail():
    assert is_permanent_fail(RuntimeError("600519.SH incomplete days: 2/5"))
    assert is_permanent_fail(RuntimeError("600519.SH parsed 0 rows"))
    assert is_permanent_fail(RuntimeError("000001.SH returned 0 rows"), "000001.SH")
    assert not is_permanent_fail(RuntimeError("600519.SH returned 0 rows"), "600519.SH")
    assert not is_permanent_fail(RuntimeError("network error"))
    assert not is_permanent_fail(RuntimeError("10001001 用户未登录"))


def test_is_session_error():
    assert is_session_error(RuntimeError("10001001 用户未登录"))
    assert not is_session_error(RuntimeError("network error"))


def test_run_daily_fetch_skips_warehouse_complete(storage_env):
    from ck_data.warehouse import Warehouse

    root = storage_env / "ssd" / "warehouse"
    wh = Warehouse(root_dir=root)
    existing = pd.DataFrame([
        {
            "symbol": "600519.SH",
            "date": pd.Timestamp("2026-06-12"),
            "open": 1,
            "high": 1,
            "low": 1,
            "close": 1,
            "volume": 1,
            "amount": 1,
            "pe_ttm": 1.0,
            "pb_mrq": 1.0,
            "ps_ttm": 1.0,
        }
    ])
    wh.save_daily(existing)

    with patch("ck_data.sources.baostock_daily.fetch_symbol_batch") as mock_batch:
        result = run_daily_fetch(
            ["600519.SH"],
            "2026-06-12",
            "2026-06-12",
            warehouse=wh,
        )
        mock_batch.assert_not_called()
    assert len(result) == 1
    assert result.iloc[0]["symbol"] == "600519.SH"


def test_run_daily_fetch_saves_via_batch(storage_env):
    from ck_data.warehouse import Warehouse

    root = storage_env / "ssd" / "warehouse"
    wh = Warehouse(root_dir=root)
    frame = pd.DataFrame([
        {
            "symbol": "600519.SH",
            "date": pd.Timestamp("2026-06-12"),
            "open": 100,
            "high": 101,
            "low": 99,
            "close": 100,
            "preclose": 99,
            "volume": 1000,
            "amount": 1e5,
            "turnover": 0.1,
            "trade_status": 1,
            "pct_chg": 1.0,
            "pe_ttm": 20.0,
            "pb_mrq": 5.0,
            "ps_ttm": 8.0,
            "adj_factor": 1.0,
        }
    ])

    state = {"done": [], "failed": {}, "total": 1}

    def fake_batch(batch, start_date, end_date, *, warehouse, state, expected_days, **kwargs):
        warehouse.save_daily(frame)
        state["done"] = batch.copy()
        return batch, []

    with patch("ck_data.sources.baostock_daily.fetch_symbol_batch", side_effect=fake_batch):
        result = run_daily_fetch(
            ["600519.SH"],
            "2026-06-12",
            "2026-06-12",
            warehouse=wh,
            progress_state=state,
        )

    assert state["done"] == ["600519.SH"]
    assert len(result) == 1
    assert result.iloc[0]["pe_ttm"] == pytest.approx(20.0)


@pytest.fixture
def storage_env(monkeypatch, tmp_path):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    (tmp_path / "ssd").mkdir()
    (tmp_path / "runtime").mkdir()
    yield tmp_path


def test_range_fetch_uses_one_request_per_symbol(monkeypatch):
    monkeypatch.setenv("CK_BAOSTOCK_RANGE", "1")
    with patch("ck_data.sources.baostock_daily._fetch_range") as fetch:
        run_daily_fetch(["600519.SH"], "2026-06-10", "2026-06-12")
    assert [c.args[1:] for c in fetch.call_args_list] == [("2026-06-10", "2026-06-12")]


def test_range_fetch_retains_partial_listing_without_claiming_complete(monkeypatch, storage_env):
    from ck_data.warehouse import Warehouse
    from ck_data.sources import baostock_daily as src

    monkeypatch.setenv("CK_BAOSTOCK_RANGE", "1")
    monkeypatch.setattr(src, "_ensure_login", lambda bs: None)
    monkeypatch.setattr(src.time, "sleep", lambda _: None)
    monkeypatch.setattr(src, "fetch_one_symbol", lambda *args: [
        {"symbol": "600519.SH", "date": "2026-06-12", "close": 100.0}
    ])
    state = {}
    with patch("baostock.logout"):
        result = run_daily_fetch(["600519.SH"], "2026-06-10", "2026-06-12",
                                 warehouse=Warehouse(), progress_state=state)
    assert len(result) == 1
    assert not state["done"]
    assert "600519.SH" in state["failed"]
