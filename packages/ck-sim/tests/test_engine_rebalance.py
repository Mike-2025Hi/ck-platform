"""Sim engine weekly rebalance and score gate tests (TAS-T5)."""
import json
from datetime import datetime

from ck_sim.account import Position, SimAccount
from ck_sim.engine import SimEngine
from quotes_helpers import utc_on_local_day, write_fresh_quotes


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


def test_run_once_skips_buys_when_already_bought_today(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    _write_rankings(
        runtime,
        [
            {"rank": 1, "symbol": "600519.SH", "score": 90},
            {"rank": 2, "symbol": "000001.SZ", "score": 85},
        ],
    )
    now = datetime(2026, 6, 16, 10, 0, 0)
    _write_quotes(
        runtime,
        ["600519.SH", "000001.SZ"],
        updated_at=utc_on_local_day(now),
    )

    acct = SimAccount(
        account_id="trend_main",
        cash=100_000,
        initial_capital=100_000,
        last_signal_buy_date="2026-06-16",
    )
    acct.save()

    class _TueDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr("ck_sim.engine.datetime", _TueDatetime)
    engine = SimEngine(account_id="trend_main", config=_tier1_config())
    assert engine.run_once() == 0

    acct2 = SimAccount.load("trend_main")
    assert not acct2.positions
    assert not acct2.trades


def test_run_once_monday_signal_sells_below_threshold(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    _write_rankings(
        runtime,
        [
            {"rank": 1, "symbol": "000001.SZ", "score": 90},
        ],
    )
    now = datetime(2026, 6, 15, 10, 0, 0)
    _write_quotes(
        runtime,
        ["600519.SH", "000001.SZ"],
        updated_at=utc_on_local_day(now),
    )

    acct = SimAccount(
        account_id="trend_main",
        cash=50_000,
        initial_capital=100_000,
        positions={"600519.SH": Position("600519.SH", 1000, 10.0, "2026-06-10")},
    )
    acct.save()

    class _MonDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr("ck_sim.engine.datetime", _MonDatetime)
    engine = SimEngine(account_id="trend_main", config=_tier1_config())
    assert engine.run_once() == 0

    acct2 = SimAccount.load("trend_main")
    assert "600519.SH" not in acct2.positions
    assert acct2.last_signal_sell_date == "2026-06-15"
    sells = [t for t in acct2.trades if t["side"] == "sell" and t["symbol"] == "600519.SH"]
    assert len(sells) == 1


def test_run_once_buys_only_above_buy_score_min(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    _write_rankings(
        runtime,
        [
            {"rank": 1, "symbol": "600519.SH", "score": 85},
            {"rank": 2, "symbol": "000001.SZ", "score": 70},
        ],
    )
    now = datetime(2026, 6, 15, 10, 0, 0)
    _write_quotes(
        runtime,
        ["600519.SH", "000001.SZ"],
        updated_at=utc_on_local_day(now),
    )

    acct = SimAccount(
        account_id="trend_main",
        cash=100_000,
        initial_capital=100_000,
        last_rebalance_date="",
    )
    acct.save()

    class _MonDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr("ck_sim.engine.datetime", _MonDatetime)
    engine = SimEngine(account_id="trend_main", config=_tier1_config())
    assert engine.run_once() == 0

    acct2 = SimAccount.load("trend_main")
    assert "600519.SH" in acct2.positions
    assert "000001.SZ" not in acct2.positions
    assert acct2.last_signal_buy_date == "2026-06-15"
    assert len(acct2.trades) == 1
    assert acct2.trades[0]["symbol"] == "600519.SH"


def test_run_once_skips_trades_when_quotes_stale(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    _write_rankings(
        runtime,
        [{"rank": 1, "symbol": "600519.SH", "score": 90}],
    )
    stale = datetime(2026, 6, 14, 10, 0, 0)
    _write_quotes(runtime, ["600519.SH"], updated_at=utc_on_local_day(stale))

    acct = SimAccount(
        account_id="trend_main",
        cash=100_000,
        initial_capital=100_000,
    )
    acct.save()

    now = datetime(2026, 6, 16, 10, 0, 0)

    class _NowDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr("ck_sim.engine.datetime", _NowDatetime)
    engine = SimEngine(account_id="trend_main", config=_tier1_config())
    assert engine.run_once() == 0

    acct2 = SimAccount.load("trend_main")
    assert not acct2.positions
    assert not acct2.trades
    assert acct2.last_signal_buy_date == ""
