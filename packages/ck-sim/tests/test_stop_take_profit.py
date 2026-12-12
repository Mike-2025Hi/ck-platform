"""Stop-loss and take-profit engine tests (SIM-A4/A5)."""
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


def _write_quotes(runtime, symbols, *, price: float = 10.0, updated_at: str | None = None):
    write_fresh_quotes(runtime, symbols, price=price, updated_at=updated_at)


def _engine_config(**overrides):
    base = {
        "account_id": "trend_main",
        "initial_capital": 100_000,
        "max_positions": 8,
        "rebalance_freq": "weekly",
        "trading_rules": "weekly_quant",
        "stop_loss_pct": -8.0,
        "take_profit_pct": 15.0,
        "buy_score_min": 80,
        "sell_score_max": 30,
        "commission_rate": 0.0003,
        "slippage_rate": 0.0,
        "use_bid_ask": False,
    }
    base.update(overrides)
    return base


def test_stop_loss_triggers_on_tuesday(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    _write_rankings(runtime, [{"rank": 1, "symbol": "000001.SZ", "score": 90}])
    now = datetime(2026, 6, 16, 10, 0, 0)
    _write_quotes(
        runtime,
        ["600519.SH", "000001.SZ"],
        price=9.1,
        updated_at=utc_on_local_day(now),
    )

    acct = SimAccount(
        account_id="trend_main",
        cash=50_000,
        initial_capital=100_000,
        positions={"600519.SH": Position("600519.SH", 1000, 10.0, "2026-06-10")},
    )
    acct.save()

    class _TueDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr("ck_sim.engine.datetime", _TueDatetime)
    engine = SimEngine(account_id="trend_main", config=_engine_config())
    assert engine.run_once() == 0

    acct2 = SimAccount.load("trend_main")
    assert "600519.SH" not in acct2.positions
    sells = [t for t in acct2.trades if t["side"] == "sell" and t["symbol"] == "600519.SH"]
    assert len(sells) == 1


def test_take_profit_triggers_on_tuesday(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    _write_rankings(runtime, [{"rank": 1, "symbol": "000001.SZ", "score": 90}])
    now = datetime(2026, 6, 16, 10, 0, 0)
    _write_quotes(
        runtime,
        ["600519.SH", "000001.SZ"],
        price=11.6,
        updated_at=utc_on_local_day(now),
    )

    acct = SimAccount(
        account_id="trend_main",
        cash=50_000,
        initial_capital=100_000,
        positions={"600519.SH": Position("600519.SH", 1000, 10.0, "2026-06-10")},
    )
    acct.save()

    class _TueDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr("ck_sim.engine.datetime", _TueDatetime)
    engine = SimEngine(account_id="trend_main", config=_engine_config())
    assert engine.run_once() == 0

    acct2 = SimAccount.load("trend_main")
    assert "600519.SH" not in acct2.positions
    sells = [t for t in acct2.trades if t["side"] == "sell" and t["symbol"] == "600519.SH"]
    assert len(sells) == 1
