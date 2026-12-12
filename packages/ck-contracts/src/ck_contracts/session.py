"""Shared A-share session calendar helpers."""
from __future__ import annotations

from datetime import datetime, time

_AM_OPEN = time(9, 30)
_AM_CLOSE = time(11, 30)
_PM_OPEN = time(13, 0)
_PM_CLOSE = time(15, 0)
_SESSION_END = time(15, 5)


def is_trading_weekday(now: datetime | None = None) -> bool:
    ref = now or datetime.now()
    return ref.weekday() < 5


def is_session_open(now: datetime | None = None) -> bool:
    ref = now or datetime.now()
    if not is_trading_weekday(ref):
        return False
    t = ref.time()
    am = _AM_OPEN <= t <= _AM_CLOSE
    pm = _PM_OPEN <= t <= _PM_CLOSE
    return am or pm


def session_should_exit(now: datetime | None = None) -> bool:
    ref = now or datetime.now()
    return ref.time() >= _SESSION_END
