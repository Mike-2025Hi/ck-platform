import numpy as np
import pandas as pd
import pytest

from ck_research.metrics import equity_curve_from_trades, summarize_metrics


def test_summarize_metrics_known_equity_series():
    dates = pd.date_range("2024-01-02", periods=5, freq="B")
    equity = pd.Series([100.0, 105.0, 103.0, 108.0, 110.0], index=dates)

    metrics = summarize_metrics(equity)

    returns = equity.pct_change().dropna()
    expected_sharpe = float(returns.mean() / returns.std(ddof=1) * np.sqrt(252))
    n = len(returns)
    expected_ann = float((equity.iloc[-1] / equity.iloc[0]) ** (252 / n) - 1.0)
    running_max = equity.cummax()
    expected_max_dd = float(((equity - running_max) / running_max).min())

    assert metrics["sharpe"] == pytest.approx(expected_sharpe, rel=1e-6)
    assert metrics["ann_return"] == pytest.approx(expected_ann, rel=1e-6)
    assert metrics["max_dd"] == pytest.approx(expected_max_dd, rel=1e-6)


def test_summarize_metrics_empty_series():
    equity = pd.Series(dtype=float)
    metrics = summarize_metrics(equity)
    assert metrics == {"sharpe": 0.0, "ann_return": 0.0, "max_dd": 0.0}


def test_equity_curve_from_trades_buy_hold_sell():
    price_panel = pd.DataFrame([
        {"date": "2024-01-02", "symbol": "600519.SH", "close": 10.0},
        {"date": "2024-01-03", "symbol": "600519.SH", "close": 11.0},
        {"date": "2024-01-04", "symbol": "600519.SH", "close": 11.0},
    ])
    trades = [
        {
            "date": "2024-01-02",
            "symbol": "600519.SH",
            "side": "buy",
            "quantity": 100,
            "price": 10.0,
            "commission": 0.0,
        },
        {
            "date": "2024-01-04",
            "symbol": "600519.SH",
            "side": "sell",
            "quantity": 100,
            "price": 11.0,
            "commission": 0.0,
        },
    ]

    curve = equity_curve_from_trades(trades, initial_capital=10_000.0, price_panel=price_panel)

    assert list(curve.index) == list(pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"]))
    assert curve.iloc[0] == pytest.approx(10_000.0)
    assert curve.iloc[1] == pytest.approx(10_100.0)
    assert curve.iloc[2] == pytest.approx(10_100.0)


def test_equity_curve_from_trades_matches_worker_shape():
    price_panel = pd.DataFrame([
        {"date": "2024-01-02", "symbol": "AAA", "close": 50.0},
        {"date": "2024-01-03", "symbol": "AAA", "close": 52.0},
        {"date": "2024-01-02", "symbol": "BBB", "close": 20.0},
        {"date": "2024-01-03", "symbol": "BBB", "close": 19.0},
    ])
    trades = [
        {
            "date": "2024-01-02",
            "symbol": "AAA",
            "side": "buy",
            "quantity": 100,
            "price": 50.5,
            "commission": 1.5,
        },
        {
            "date": "2024-01-03",
            "symbol": "AAA",
            "side": "sell",
            "quantity": 100,
            "price": 51.5,
            "commission": 1.5,
        },
    ]

    curve = equity_curve_from_trades(trades, initial_capital=100_000.0, price_panel=price_panel)

    assert len(curve) == 2
    # After buy: cash = 100000 - 5050 - 1.5 = 94948.5; mtm = 94948.5 + 100*50
    assert curve.iloc[0] == pytest.approx(99_948.5)
    # After sell on day 2: flat at cash = 94948.5 + 5150 - 1.5
    assert curve.iloc[1] == pytest.approx(100_097.0)
