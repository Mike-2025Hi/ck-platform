"""Trading calendar utilities.

Determines whether a date is a trading day and finds the last closed trading day.
"""
from __future__ import annotations

import datetime
import json
from pathlib import Path

import pandas as pd

_HOLIDAYS: set[datetime.date] | None = None


def _load_holidays() -> set[datetime.date]:
    global _HOLIDAYS
    if _HOLIDAYS is not None:
        return _HOLIDAYS

    _HOLIDAYS = set()
    candidates = [
        Path("config/data/calendar.json"),
        Path("runtime/calendar.json"),
    ]
    for p in candidates:
        if p.exists():
            try:
                data = json.loads(p.read_text())
                for entry in data.get("holidays", []):
                    _HOLIDAYS.add(datetime.date.fromisoformat(entry))
            except (json.JSONDecodeError, KeyError, ValueError):
                pass
            break
    return _HOLIDAYS


def is_trading_day(date: datetime.date) -> bool:
    """Return True if date is a trading day (Mon-Fri, not holiday)."""
    if date.weekday() >= 5:
        return False
    holidays = _load_holidays()
    return date not in holidays


def last_closed_trading_day() -> datetime.date:
    """Return the most recent closed trading day."""
    today = datetime.date.today()
    candidate = today - datetime.timedelta(days=1)
    while not is_trading_day(candidate):
        candidate -= datetime.timedelta(days=1)
    return candidate


def next_trading_day(after: datetime.date) -> datetime.date:
    """Return the first trading day strictly after ``after``."""
    candidate = after + datetime.timedelta(days=1)
    while not is_trading_day(candidate):
        candidate += datetime.timedelta(days=1)
    return candidate


def trading_day_range(start: str, end: str) -> pd.DatetimeIndex:
    """Return all trading days between start and end (inclusive).

    Args:
        start: Start date in YYYY-MM-DD format.
        end: End date in YYYY-MM-DD format.

    Returns:
        pd.DatetimeIndex of trading days (Mon-Fri, excluding holidays).
    """
    start_date = datetime.date.fromisoformat(start)
    end_date = datetime.date.fromisoformat(end)
    dates = []
    current = start_date
    while current <= end_date:
        if is_trading_day(current):
            dates.append(current)
        current += datetime.timedelta(days=1)
    return pd.DatetimeIndex(dates)
