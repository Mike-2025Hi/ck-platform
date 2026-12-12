"""Rolling universe tests."""
from __future__ import annotations

import pandas as pd

from ck_research.rolling_universe import (
    build_weekly_rolling_universe,
    liquidity_top_from_panel,
    lookup_universe_at,
    use_rolling_universe,
)


def _make_panel() -> pd.DataFrame:
    rows = []
    for week in range(8):
        for day in range(5):
            dt = pd.Timestamp("2024-01-01") + pd.Timedelta(days=week * 7 + day)
            rows.append({
                "date": dt,
                "symbol": "AAA",
                "close": 10.0,
                "volume": 1_000_000,
                "amount": 1e8,
            })
            rows.append({
                "date": dt,
                "symbol": "BBB",
                "close": 20.0,
                "volume": 500_000,
                "amount": 2e7,
            })
            rows.append({
                "date": dt,
                "symbol": "CCC",
                "close": 5.0,
                "volume": 100_000,
                "amount": 1e6,
            })
    return pd.DataFrame(rows)


def test_use_rolling_universe_requires_liquidity_top_mode():
    assert use_rolling_universe({"mode": "liquidity_top", "rolling_weekly": True})
    assert not use_rolling_universe({"mode": "full", "rolling_weekly": True})
    assert not use_rolling_universe({"mode": "liquidity_top", "symbols": ["600519.SH"]})


def test_liquidity_top_from_panel_respects_top_n():
    panel = _make_panel()
    cfg = {"top_n": 1, "min_avg_amount": 1e6, "min_list_days": 5}
    chosen = liquidity_top_from_panel(panel, "2024-02-15", cfg)
    assert chosen == ["AAA"]


def test_build_weekly_rolling_universe_produces_stable_week_keys():
    panel = _make_panel()
    cfg = {"top_n": 2, "min_avg_amount": 1e6, "min_list_days": 5}
    ubd = build_weekly_rolling_universe(panel, "2024-01-01", "2024-03-01", cfg)
    assert ubd
    for ts, syms in ubd.items():
        assert len(syms) <= 2
        assert isinstance(ts, pd.Timestamp)


def test_lookup_universe_at_falls_back_to_prior_week():
    ubd = {
        pd.Timestamp("2024-01-05"): {"AAA", "BBB"},
        pd.Timestamp("2024-01-12"): {"BBB", "CCC"},
    }
    assert lookup_universe_at(ubd, pd.Timestamp("2024-01-12")) == {"BBB", "CCC"}
    assert lookup_universe_at(ubd, pd.Timestamp("2024-01-10")) == {"AAA", "BBB"}
