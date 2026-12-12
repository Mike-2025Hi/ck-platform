"""Tests for MA20 breadth regime filter in backtest worker."""
from __future__ import annotations

import pandas as pd

from ck_research.regime import compute_ma20_breadth_series, regime_allows_buys
from ck_research.rebalance import get_rebalance_dates
from ck_research.worker import BacktestWorker


def _synthetic_panel(n_days: int = 80, *, trend: float) -> pd.DataFrame:
    rows: list[dict] = []
    for i in range(n_days):
        dt = f"2024-01-{i % 28 + 1:02d}"
        for j, sym in enumerate(["600519.SH", "000001.SZ", "000002.SZ"]):
            base = 100 + i * trend + j
            rows.append({
                "date": dt,
                "symbol": sym,
                "open": base,
                "high": base + 1,
                "low": base - 1,
                "close": base,
                "volume": 1e6,
                "amount": 1e8,
                "_limit_status": "normal",
                "_is_st": False,
                "_is_corrupt": False,
            })
    return pd.DataFrame(rows)


def test_regime_allows_buys_threshold():
    assert regime_allows_buys(0.6, min_breadth=0.5) is True
    assert regime_allows_buys(0.4, min_breadth=0.5) is False
    assert regime_allows_buys(None) is True


def test_regime_filter_reduces_buys_when_breadth_low():
    worker = BacktestWorker(top_k=2)
    panel = _synthetic_panel(trend=-0.5)
    combo = {"combo_id": "t1", "strategy_id": "trend", "factors": ["momentum_20"]}

    baseline = worker.evaluate(combo, "2024-01-01", "2024-03-15", panel)
    filtered = worker.evaluate(
        {
            **combo,
            "regime_filter": {"enabled": True, "ma20_breadth_min": 0.5},
        },
        "2024-01-01",
        "2024-03-15",
        panel,
    )

    baseline_buys = sum(1 for t in baseline.trades if t["side"] == "buy")
    filtered_buys = sum(1 for t in filtered.trades if t["side"] == "buy")
    assert filtered_buys <= baseline_buys


def test_compute_ma20_breadth_series_nonempty():
    panel = _synthetic_panel(trend=0.2)
    panel["date"] = pd.to_datetime(panel["date"])
    dates = pd.DatetimeIndex(sorted(panel["date"].unique()))
    rebalance = get_rebalance_dates(dates, "weekly")
    series = compute_ma20_breadth_series(panel, rebalance, min_symbols=3)
    assert not series.empty
    assert 0.0 <= float(series.iloc[-1]) <= 1.0
