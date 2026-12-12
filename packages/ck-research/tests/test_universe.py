"""Universe selection tests."""
from __future__ import annotations

import pandas as pd

from ck_research.universe import liquidity_top_n, select_universe, small_cap_bottom_n


def test_small_cap_bottom_prefers_lower_cap_proxy():
    panel = pd.DataFrame([
        {"symbol": "AAA", "date": "2024-06-01", "close": 10.0, "volume": 1000, "amount": 1e7},
        {"symbol": "BBB", "date": "2024-06-01", "close": 100.0, "volume": 1000, "amount": 1e8},
        {"symbol": "CCC", "date": "2024-06-01", "close": 5.0, "volume": 500, "amount": 2.5e6},
    ])
    chosen = small_cap_bottom_n(panel, ["AAA", "BBB", "CCC"], bottom_n=2, min_avg_amount=1e6)
    assert chosen[0] == "CCC"
    assert len(chosen) == 2


def test_liquidity_top_prefers_higher_amount():
    panel = pd.DataFrame([
        {"symbol": "AAA", "date": "2024-06-01", "close": 10.0, "volume": 1000, "amount": 1e7},
        {"symbol": "BBB", "date": "2024-06-01", "close": 100.0, "volume": 1000, "amount": 1e8},
    ])
    chosen = liquidity_top_n(panel, ["AAA", "BBB"], top_n=1, min_avg_amount=1e6)
    assert chosen == ["BBB"]


def test_select_universe_honors_symbol_override():
    out = select_universe({}, end_date="2024-06-30", symbols_override=["600519.SH"])
    assert out == ["600519.SH"]
