"""Quotes guard tests."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from ck_sim.quotes_guard import ensure_fresh_quotes


def _write_quotes(runtime: Path, *, age_sec: int = 0) -> None:
    updated = datetime.now(timezone.utc).timestamp() - age_sec
    ts = datetime.fromtimestamp(updated, tz=timezone.utc).isoformat()
    payload = {
        "updated_at": ts,
        "quotes": {"600519.SH": {"price": 100.0, "ask1": 100.1, "bid1": 99.9}},
    }
    market = runtime / "market"
    market.mkdir(parents=True, exist_ok=True)
    market.joinpath("quotes.json").write_text(json.dumps(payload), encoding="utf-8")


def test_ensure_fresh_quotes_skips_subprocess_when_fresh(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    _write_quotes(runtime, age_sec=0)

    with patch("ck_sim.quotes_guard._run_market_feed_once") as refresh:
        assert ensure_fresh_quotes() is True
        refresh.assert_not_called()


def test_ensure_fresh_quotes_refreshes_when_stale(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    _write_quotes(runtime, age_sec=3600)

    calls = {"n": 0}

    def _refresh() -> None:
        calls["n"] += 1
        _write_quotes(runtime, age_sec=0)

    with patch("ck_sim.quotes_guard._run_market_feed_once", side_effect=_refresh):
        with patch("ck_sim.quotes_guard.try_kickstart_market_daemon"):
            assert ensure_fresh_quotes() is True
    assert calls["n"] == 1


def test_ensure_fresh_quotes_returns_false_after_timeout(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    _write_quotes(runtime, age_sec=3600)

    with patch("ck_sim.quotes_guard._run_market_feed_once"):
        with patch("ck_sim.quotes_guard.time.sleep", return_value=None):
            with patch("ck_sim.quotes_guard._freshness_config", return_value=(120, 0)):
                assert ensure_fresh_quotes() is False
