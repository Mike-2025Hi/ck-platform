"""Tests for ck_data.trading_calendar."""
import datetime

import pandas as pd

from ck_data.trading_calendar import (
    is_trading_day,
    last_closed_trading_day,
    next_trading_day,
    trading_day_range,
)


class TestIsTradingDay:
    def test_weekday_is_trading_day(self):
        """Monday through Friday are trading days."""
        # 2026-01-05 is a Monday
        for day in range(5, 10):
            date = datetime.date(2026, 1, day)
            assert is_trading_day(date), f"{date} should be a trading day"

    def test_saturday_not_trading_day(self):
        """Saturday is not a trading day."""
        date = datetime.date(2026, 1, 10)
        assert not is_trading_day(date)

    def test_sunday_not_trading_day(self):
        """Sunday is not a trading day."""
        date = datetime.date(2026, 1, 11)
        assert not is_trading_day(date)


class TestLastClosedTradingDay:
    def test_returns_past_date(self):
        """last_closed_trading_day returns a date before today."""
        result = last_closed_trading_day()
        today = datetime.date.today()
        assert result < today

    def test_returns_weekday(self):
        """last_closed_trading_day returns a weekday (Mon-Fri)."""
        result = last_closed_trading_day()
        assert result.weekday() < 5

    def test_is_trading_day(self):
        """last_closed_trading_day returns a trading day."""
        result = last_closed_trading_day()
        assert is_trading_day(result)


class TestNextTradingDay:
    def test_after_friday_returns_monday(self):
        result = next_trading_day(datetime.date(2026, 1, 9))  # Fri
        assert result == datetime.date(2026, 1, 12)  # Mon

    def test_after_weekday_returns_next_day(self):
        result = next_trading_day(datetime.date(2026, 1, 5))  # Mon
        assert result == datetime.date(2026, 1, 6)  # Tue


class TestTradingDayRange:
    def test_returns_datetimeindex(self):
        """trading_day_range returns a pd.DatetimeIndex."""
        result = trading_day_range("2026-01-05", "2026-01-09")
        assert isinstance(result, pd.DatetimeIndex)

    def test_monday_to_friday_week_has_5_days(self):
        """A full Mon-Fri week returns exactly 5 trading days."""
        result = trading_day_range("2026-01-05", "2026-01-09")
        assert len(result) == 5

    def test_includes_weekend_days_are_skipped(self):
        """Dates spanning a weekend exclude Sat/Sun."""
        result = trading_day_range("2026-01-09", "2026-01-12")  # Fri → Mon
        assert len(result) == 2  # Fri + Mon only

    def test_start_equals_end_single_day(self):
        """When start == end, returns a single day if it's a trading day."""
        result = trading_day_range("2026-01-05", "2026-01-05")
        assert len(result) == 1

    def test_start_equals_end_weekend_empty(self):
        """When start == end on a weekend, returns empty."""
        result = trading_day_range("2026-01-10", "2026-01-10")  # Saturday
        assert len(result) == 0

    def test_end_before_start_raises(self):
        """When end is before start, no result but shouldn't crash."""
        result = trading_day_range("2026-01-09", "2026-01-05")
        assert len(result) == 0

    def test_start_date_inclusive(self):
        """Start date is included in the range."""
        result = trading_day_range("2026-01-05", "2026-01-09")
        assert pd.Timestamp("2026-01-05") in result

    def test_end_date_inclusive(self):
        """End date is included in the range."""
        result = trading_day_range("2026-01-05", "2026-01-09")
        assert pd.Timestamp("2026-01-09") in result
