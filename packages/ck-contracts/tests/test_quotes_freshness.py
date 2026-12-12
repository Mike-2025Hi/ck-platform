from datetime import datetime, timezone

from ck_contracts.quotes_freshness import is_quotes_fresh, parse_quotes_updated_at


def test_is_quotes_fresh_when_recent_and_today():
    now = datetime(2026, 6, 16, 10, 0, 0)
    payload = {
        "updated_at": datetime(2026, 6, 16, 2, 0, 0, tzinfo=timezone.utc).isoformat(),
        "quotes": {"600519.SH": {"price": 100.0}},
    }
    ok, reason = is_quotes_fresh(payload, now=now, max_age_sec=120, require_today=True)
    assert ok, reason


def test_is_quotes_fresh_rejects_missing_updated_at():
    payload = {"quotes": {"600519.SH": {"price": 100.0}}}
    ok, reason = is_quotes_fresh(payload, now=datetime(2026, 6, 16, 10, 0, 0))
    assert not ok
    assert reason == "missing updated_at"


def test_is_quotes_fresh_rejects_stale_age():
    now = datetime(2026, 6, 16, 10, 0, 0)
    payload = {
        "updated_at": datetime(2026, 6, 16, 1, 0, 0, tzinfo=timezone.utc).isoformat(),
        "quotes": {"600519.SH": {"price": 100.0}},
    }
    ok, reason = is_quotes_fresh(payload, now=now, max_age_sec=60, require_today=False)
    assert not ok
    assert "age" in reason


def test_is_quotes_fresh_rejects_yesterday_during_session():
    now = datetime(2026, 6, 16, 10, 0, 0)
    payload = {
        "updated_at": datetime(2026, 6, 15, 2, 0, 0, tzinfo=timezone.utc).isoformat(),
        "quotes": {"600519.SH": {"price": 100.0}},
    }
    ok, reason = is_quotes_fresh(payload, now=now, max_age_sec=90000, require_today=True)
    assert not ok
    assert reason == "updated_at not today"


def test_parse_quotes_updated_at_accepts_z_suffix():
    payload = {"updated_at": "2026-06-16T02:00:00Z"}
    parsed = parse_quotes_updated_at(payload)
    assert parsed is not None
    assert parsed.tzinfo is not None
