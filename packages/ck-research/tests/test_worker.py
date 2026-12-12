from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ck_research.metrics import equity_curve_from_trades, summarize_metrics
from ck_research.rebalance import ExecutionConfig, get_rebalance_dates
from ck_research.worker import BacktestWorker, rank_signals


def test_rank_signals_excludes_nan():
    row = pd.Series({"A": 1.0, "B": np.nan, "C": 3.0, "D": np.inf})
    ranked = rank_signals(row, top_k=2)
    assert ranked == ["C", "A"]


def test_worker_defaults_workers_one():
    worker = BacktestWorker.from_defaults(
        config_root=Path(__file__).resolve().parents[3],
    )
    assert worker.workers == 1


def test_worker_evaluate_runs_with_execution_guards():
    worker = BacktestWorker(top_k=1)
    rows = []
    for i in range(60):
        rows.append({
            "date": f"2024-01-{i % 28 + 1:02d}",
            "symbol": "600519.SH",
            "open": 100 + i * 0.1,
            "high": 101 + i * 0.1,
            "low": 99 + i * 0.1,
            "close": 100 + i * 0.1,
            "volume": 1e6,
            "amount": 1e8,
            "_limit_status": "normal",
            "_is_st": False,
            "_is_corrupt": False,
        })
        rows.append({
            "date": f"2024-01-{i % 28 + 1:02d}",
            "symbol": "000001.SZ",
            "open": 50 + i * 0.05,
            "high": 51 + i * 0.05,
            "low": 49 + i * 0.05,
            "close": 50 + i * 0.05,
            "volume": 1e6,
            "amount": 1e8,
            "_limit_status": "normal",
            "_is_st": False,
            "_is_corrupt": False,
        })
    price_data = pd.DataFrame(rows)
    result = worker.evaluate(
        {"combo_id": "t1", "strategy_id": "trend", "factors": ["momentum_20"]},
        "2024-01-01",
        "2024-02-28",
        price_data,
    )
    assert "total_return" in result.metrics
    assert isinstance(result.trades, list)
    for key in ("sharpe", "ann_return", "max_dd"):
        assert key in result.metrics
        assert isinstance(result.metrics[key], float)
    assert result.metrics["max_dd"] <= 0.0
    panel = price_data.copy()
    panel["date"] = pd.to_datetime(panel["date"])
    panel = panel[(panel["date"] >= "2024-01-01") & (panel["date"] <= "2024-02-28")]
    equity = equity_curve_from_trades(
        result.trades,
        initial_capital=worker.initial_capital,
        price_panel=panel,
    )
    expected = summarize_metrics(equity)
    assert result.metrics["sharpe"] == pytest.approx(expected["sharpe"], rel=1e-6)
    assert result.metrics["ann_return"] == pytest.approx(expected["ann_return"], rel=1e-6)
    assert result.metrics["max_dd"] == pytest.approx(expected["max_dd"], rel=1e-6)


def test_worker_respects_universe_by_date():
    worker = BacktestWorker(top_k=1)
    rows = []
    for i in range(60):
        day = f"2024-01-{i % 28 + 1:02d}"
        rows.append({
            "date": day,
            "symbol": "600519.SH",
            "open": 100 + i * 0.1,
            "high": 101 + i * 0.1,
            "low": 99 + i * 0.1,
            "close": 100 + i * 0.1,
            "volume": 1e6,
            "amount": 1e8,
            "_limit_status": "normal",
            "_is_st": False,
            "_is_corrupt": False,
        })
        rows.append({
            "date": day,
            "symbol": "000001.SZ",
            "open": 50 + i * 0.05,
            "high": 51 + i * 0.05,
            "low": 49 + i * 0.05,
            "close": 50 + i * 0.05,
            "volume": 1e6,
            "amount": 1e8,
            "_limit_status": "normal",
            "_is_st": False,
            "_is_corrupt": False,
        })
    price_data = pd.DataFrame(rows)
    ubd = {pd.Timestamp("2024-01-01"): {"600519.SH"}}
    result = worker.evaluate(
        {"combo_id": "t1", "strategy_id": "trend", "factors": ["momentum_20"]},
        "2024-01-01",
        "2024-02-28",
        price_data,
        universe_by_date=ubd,
    )
    traded_symbols = {t["symbol"] for t in result.trades}
    assert traded_symbols.issubset({"600519.SH"})


def test_compute_factors_registered():
    worker = BacktestWorker()
    df = pd.DataFrame([
        {"date": "2024-01-02", "symbol": "600519.SH", "close": 100},
        {"date": "2024-01-03", "symbol": "600519.SH", "close": 101},
    ] * 25)
    out = worker.compute_factors(["momentum_20"], df)
    assert not out.empty or len(df) < 21


def test_compute_factors_loads_lane_modules_when_lane_id_given(monkeypatch):
    """Post-run analyzers pass lane_id without evaluate(); lane modules must load first."""
    from ck_research.factors.base import load_lane_factors

    calls: list[str] = []

    def spy(lid: str) -> None:
        calls.append(lid)
        load_lane_factors(lid)

    monkeypatch.setattr("ck_research.worker.load_lane_factors", spy)

    worker = BacktestWorker()
    panel = _synthetic_price_panel(n_days=40)
    worker.compute_factors(
        ["vol_breakout_20", "vol_price_trend"],
        panel,
        lane_id="trend",
        use_cache=False,
    )
    assert calls == ["trend"]


def _synthetic_price_panel(n_days: int = 60) -> pd.DataFrame:
    rows = []
    for i in range(n_days):
        day = pd.Timestamp("2024-01-02") + pd.Timedelta(days=i)
        if day.weekday() >= 5:
            continue
        for sym, base in (("600519.SH", 100.0), ("000001.SZ", 50.0)):
            px = base + i * 0.1
            rows.append({
                "date": day.strftime("%Y-%m-%d"),
                "symbol": sym,
                "open": px,
                "high": px + 1,
                "low": px - 1,
                "close": px,
                "volume": 1e6,
                "amount": 1e8,
                "_limit_status": "normal",
                "_is_st": False,
                "_is_corrupt": False,
            })
    return pd.DataFrame(rows)


def test_worker_trades_only_on_scheduled_rebalance_days():
    price_data = _synthetic_price_panel(n_days=120)
    combo = {"combo_id": "t1", "strategy_id": "trend", "factors": ["momentum_20"]}
    window_start = "2024-01-02"
    window_end = "2024-06-30"
    result = BacktestWorker(
        top_k=1,
        execution=ExecutionConfig(rebalance_freq="weekly"),
    ).evaluate(combo, window_start, window_end, price_data)
    panel = price_data.copy()
    panel["date"] = pd.to_datetime(panel["date"])
    trading_dates = pd.DatetimeIndex(sorted(panel["date"].unique()))
    rebalance_days = set(get_rebalance_dates(trading_dates, "weekly"))
    assert result.trades
    for trade in result.trades:
        assert pd.Timestamp(trade["date"]) in rebalance_days



@pytest.mark.parametrize("thresholds", [False, True])
@pytest.mark.parametrize("reason,price", [("limit_down", 10), ("suspended", np.nan),
                                           ("normal", np.nan), ("normal", 0)])
def test_unsold_position_survives_until_fill(thresholds, reason, price):
    worker = BacktestWorker()
    holdings = {"A": 100}
    dates = {"A": "2026-06-09"}
    trades = []
    rebalance = worker._rebalance_top_k_rotation
    kwargs = {}
    if thresholds:
        rebalance = worker._rebalance_with_thresholds
        kwargs["exec_cfg"] = worker.execution
    common = dict(row=pd.Series({"B": 100.0}), k=1, cash=5000, holdings=holdings,
                  buy_dates=dates, trades=trades, **kwargs)
    cash = rebalance(dt=pd.Timestamp("2026-06-10"), prices=pd.Series({"A": price, "B": 5}),
                     day_meta=pd.DataFrame({"_limit_status": [reason]}, index=["A"]), **common)
    assert holdings == {"A": 100} and dates == {"A": "2026-06-09"}
    assert not trades and cash == 5000
    cash = rebalance(dt=pd.Timestamp("2026-06-11"), prices=pd.Series({"A": 11}),
                     day_meta=None, allow_buys=False, **common)
    assert holdings == {} and dates == {} and cash > 5000
    assert len(trades) == 1 and trades[0]["side"] == "sell"
