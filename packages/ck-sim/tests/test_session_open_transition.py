"""E2E mock: pre-open service start must trade when session opens (quant miss guard)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from ck_sim.account import SimAccount
from ck_sim.engine import SimEngine
from ck_sim.session import _sleep_between_iterations, run_session
from quotes_helpers import utc_on_local_day, write_fresh_quotes


class _FakeClock:
    """Wall clock for session helpers; monotonic tracks sleep advances."""

    def __init__(self, start: datetime) -> None:
        self.wall = start
        self.mono = 0.0

    def now(self) -> datetime:
        return self.wall

    def sleep(self, sec: float) -> None:
        self.mono += sec
        self.wall += timedelta(seconds=sec)


def _patch_clock(monkeypatch, clock: _FakeClock) -> None:
    class _FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock.wall

    monkeypatch.setattr("ck_contracts.session.datetime", _FakeDatetime)
    monkeypatch.setattr("ck_sim.engine.datetime", _FakeDatetime)
    monkeypatch.setattr("ck_sim.session.time.monotonic", lambda: clock.mono)
    monkeypatch.setattr("ck_sim.session.time.sleep", clock.sleep)


def _write_rankings(runtime, items):
    scores_dir = runtime / "scores" / "trend_main"
    scores_dir.mkdir(parents=True, exist_ok=True)
    scores_dir.joinpath("rankings.json").write_text(
        json.dumps({"items": items}),
        encoding="utf-8",
    )


def _write_quotes(runtime, symbols, *, updated_at: str | None = None):
    write_fresh_quotes(runtime, symbols, updated_at=updated_at)


def _tier1_config():
    return {
        "account_id": "trend_main",
        "initial_capital": 100_000,
        "max_positions": 8,
        "rebalance_freq": "weekly",
        "trading_rules": "weekly_quant",
        "stop_loss_pct": -8.0,
        "take_profit_pct": 15.0,
        "buy_score_min": 80,
        "sell_score_max": 30,
        "max_buys_per_cycle": 3,
        "position_ratio": 0.18,
        "commission_rate": 0.0003,
        "slippage_rate": 0.0,
        "use_bid_ask": False,
    }


def test_sleep_between_iterations_wakes_at_opening_bell(monkeypatch):
    """09:14 launch must not blind-sleep past 09:30 (quant-style miss)."""
    clock = _FakeClock(datetime(2026, 6, 15, 9, 14, 0))
    _patch_clock(monkeypatch, clock)

    _sleep_between_iterations(30 * 60)

    assert clock.wall.hour == 9
    assert clock.wall.minute == 30
    assert clock.wall.second == 0


def test_preopen_session_skips_until_open_then_buys(tmp_path, monkeypatch):
    """Full loop: start 09:14 → poll → 09:30 engine buys."""
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    _write_rankings(
        runtime,
        [
            {"rank": 1, "symbol": "600519.SH", "score": 90},
            {"rank": 2, "symbol": "000001.SZ", "score": 70},
        ],
    )
    open_time = datetime(2026, 6, 16, 9, 30, 0)
    _write_quotes(
        runtime,
        ["600519.SH", "000001.SZ"],
        updated_at=utc_on_local_day(open_time),
    )

    acct = SimAccount(
        account_id="trend_main",
        cash=100_000,
        initial_capital=100_000,
        last_signal_buy_date="",
        last_signal_sell_date="",
    )
    acct.save()

    clock = _FakeClock(datetime(2026, 6, 16, 9, 14, 0))  # Tuesday — buy allowed
    _patch_clock(monkeypatch, clock)

    sleep_calls = 0
    real_sleep_between = _sleep_between_iterations

    def _sleep_and_stop(interval_sec: int) -> None:
        nonlocal sleep_calls
        sleep_calls += 1
        if sleep_calls > 1:
            raise KeyboardInterrupt("e2e done")
        real_sleep_between(interval_sec)

    with patch("ck_sim.session.run_score_batch_all", return_value=0), patch(
        "ck_sim.session.ensure_fresh_quotes", return_value=True
    ), patch(
        "ck_sim.session.load_scoring_config", return_value={"interval_min": 30}
    ), patch("ck_sim.session.setup_service_logging"), patch(
        "ck_sim.session._sleep_between_iterations", side_effect=_sleep_and_stop
    ), patch.object(
        SimEngine,
        "from_account",
        return_value=SimEngine(account_id="trend_main", config=_tier1_config()),
    ):
        with pytest.raises(KeyboardInterrupt, match="e2e done"):
            run_session(once=False)

    acct2 = SimAccount.load("trend_main")
    assert "600519.SH" in acct2.positions
    assert acct2.last_signal_buy_date == "2026-06-16"
    assert clock.wall.hour == 9
    assert clock.wall.minute == 30


def test_preopen_session_does_not_run_engine_before_open(tmp_path, monkeypatch):
    """09:14 first loop tick must not invoke engine (no false 'already ran today')."""
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    _write_rankings(runtime, [{"rank": 1, "symbol": "600519.SH", "score": 90}])
    _write_quotes(runtime, ["600519.SH"], updated_at=utc_on_local_day(datetime(2026, 6, 16, 9, 14, 0)))

    clock = _FakeClock(datetime(2026, 6, 16, 9, 14, 0))
    _patch_clock(monkeypatch, clock)

    engine_calls = 0

    def _count_supervisor():
        nonlocal engine_calls
        engine_calls += 1
        return 0

    with patch("ck_sim.session.run_score_batch_all", return_value=0), patch(
        "ck_sim.session.run_supervisor", side_effect=_count_supervisor
    ), patch(
        "ck_sim.session.load_scoring_config", return_value={"interval_min": 30}
    ), patch("ck_sim.session.setup_service_logging"), patch(
        "ck_sim.session._sleep_between_iterations",
        side_effect=KeyboardInterrupt("stop"),
    ):
        with pytest.raises(KeyboardInterrupt):
            run_session(once=False)

    assert engine_calls == 0
