"""Session calendar unit tests."""
from datetime import datetime

from ck_contracts.session import is_session_open, is_trading_weekday, session_should_exit


def test_session_open_am():
    assert is_session_open(datetime(2026, 6, 15, 10, 0, 0))


def test_session_closed_lunch():
    assert not is_session_open(datetime(2026, 6, 15, 12, 0, 0))


def test_trading_weekday_mon():
    assert is_trading_weekday(datetime(2026, 6, 15, 10, 0, 0))


def test_not_trading_weekday_sun():
    assert not is_trading_weekday(datetime(2026, 6, 14, 10, 0, 0))


def test_session_should_exit_after_1505():
    assert session_should_exit(datetime(2026, 6, 15, 15, 5, 0))
