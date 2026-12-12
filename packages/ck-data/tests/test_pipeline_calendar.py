"""Tests for trading calendar integration in pipeline.resolve_date_range."""
from __future__ import annotations

import datetime
from unittest.mock import MagicMock, patch

import pytest

from ck_data.pipeline import resolve_date_range


@pytest.fixture
def warehouse():
    wh = MagicMock()
    wh.last_available_date.return_value = None
    wh.get_symbols_complete_for_range.return_value = set()
    return wh


@patch("ck_data.pipeline.last_closed_trading_day")
def test_resolve_date_range_end_uses_last_closed_trading_day(mock_last_closed, warehouse):
    mock_last_closed.return_value = datetime.date(2024, 5, 31)

    start, end = resolve_date_range({"start_date": "2020-01-01"}, "full", warehouse)

    assert end == "2024-05-31"
    mock_last_closed.assert_called_once()


@patch("ck_data.pipeline.load_last_refresh")
@patch("ck_data.pipeline.last_closed_trading_day")
def test_resolve_date_range_incremental_skips_weekend_after_friday(
    mock_last_closed,
    mock_load_refresh,
    warehouse,
):
    mock_last_closed.return_value = datetime.date(2024, 1, 10)  # Wed
    mock_load_refresh.return_value = {"last_success_date": "2024-01-05"}  # Fri

    start, end = resolve_date_range({}, "incremental", warehouse)

    assert end == "2024-01-10"
    assert start == "2024-01-08"  # Mon, not Sat/Sun calendar +1


@patch("ck_data.pipeline.load_last_refresh")
@patch("ck_data.pipeline.last_closed_trading_day")
def test_resolve_date_range_incremental_next_trading_day(
    mock_last_closed,
    mock_load_refresh,
    warehouse,
):
    mock_last_closed.return_value = datetime.date(2024, 1, 9)  # Tue
    mock_load_refresh.return_value = {"last_success_date": "2024-01-08"}  # Mon

    start, end = resolve_date_range({}, "incremental", warehouse)

    assert start == "2024-01-09"
    assert end == "2024-01-09"


@patch("ck_data.pipeline.load_last_refresh")
@patch("ck_data.pipeline.last_closed_trading_day")
def test_resolve_date_range_incremental_already_up_to_date(
    mock_last_closed,
    mock_load_refresh,
    warehouse,
):
    mock_last_closed.return_value = datetime.date(2024, 1, 5)  # Fri
    mock_load_refresh.return_value = {"last_success_date": "2024-01-05"}

    start, end = resolve_date_range({}, "incremental", warehouse)

    assert start == "2024-01-08"  # next Mon
    assert end == "2024-01-05"
    assert start > end


@patch("ck_data.pipeline.load_last_refresh")
@patch("ck_data.pipeline.last_closed_trading_day")
def test_resolve_date_range_incremental_warehouse_beats_last_refresh(
    mock_last_closed,
    mock_load_refresh,
    warehouse,
):
    mock_last_closed.return_value = datetime.date(2024, 1, 23)
    mock_load_refresh.return_value = {"last_success_date": "2024-01-23"}
    warehouse.last_available_date.return_value = "2024-01-18"

    start, end = resolve_date_range({}, "incremental", warehouse)

    assert start == "2024-01-19"
    assert end == "2024-01-23"


@patch("ck_data.pipeline.load_last_refresh")
@patch("ck_data.pipeline.last_closed_trading_day")
def test_resolve_date_range_incremental_warehouse_up_to_date(
    mock_last_closed,
    mock_load_refresh,
    warehouse,
):
    mock_last_closed.return_value = datetime.date(2024, 1, 23)
    mock_load_refresh.return_value = {"last_success_date": "2024-01-05"}
    warehouse.last_available_date.return_value = "2024-01-23"
    symbols = [f"600{i:03d}.SH" for i in range(100)]
    warehouse.get_symbols_complete_for_range.return_value = set(symbols)

    start, end = resolve_date_range({}, "incremental", warehouse, symbols=symbols)

    assert start == "2024-01-24"
    assert end == "2024-01-23"
    assert start > end


@patch("ck_data.pipeline.load_last_refresh")
@patch("ck_data.pipeline.last_closed_trading_day")
def test_resolve_date_range_incremental_no_last_refresh_uses_cfg_start(
    mock_last_closed,
    mock_load_refresh,
    warehouse,
):
    mock_last_closed.return_value = datetime.date(2024, 1, 10)
    mock_load_refresh.return_value = {}

    start, end = resolve_date_range({"start_date": "2023-06-01"}, "incremental", warehouse)

    assert start == "2023-06-01"
    assert end == "2024-01-10"


@patch("ck_data.pipeline.load_last_refresh")
@patch("ck_data.pipeline.last_closed_trading_day")
def test_resolve_date_range_retries_incomplete_latest_day(
    mock_last_closed,
    mock_load_refresh,
    warehouse,
):
    mock_last_closed.return_value = datetime.date(2024, 1, 23)
    mock_load_refresh.return_value = {}
    warehouse.last_available_date.return_value = "2024-01-23"
    symbols = [f"600{i:03d}.SH" for i in range(100)]
    warehouse.get_symbols_complete_for_range.return_value = set(symbols[:90])

    start, end = resolve_date_range({}, "incremental", warehouse, symbols=symbols)

    assert start == "2024-01-23"
    assert end == "2024-01-23"
