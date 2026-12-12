"""Per-account universe tests (TAS-T2)."""
import pandas as pd

from ck_sim.universe import liquidity_top_from_panel, resolve_universe_symbols


def test_liquidity_top_from_panel_top_n():
    rows = []
    dates = pd.date_range("2024-01-02", periods=60, freq="B")
    for sym, amt in [("AAA.SH", 1e9), ("BBB.SH", 1e8), ("CCC.SH", 1e7)]:
        for dt in dates:
            rows.append({
                "symbol": sym,
                "date": dt,
                "close": 10.0,
                "volume": 1e6,
                "amount": amt,
                "high": 10.5,
                "low": 9.5,
            })
    panel = pd.DataFrame(rows)
    cfg = {"top_n": 2, "min_avg_amount": 0, "min_list_days": 30}
    chosen = liquidity_top_from_panel(panel, "2024-03-28", cfg)
    assert chosen == ["AAA.SH", "BBB.SH"]


def test_resolve_universe_symbols_mode_symbols():
    cfg = {"universe": {"mode": "symbols", "symbols": ["600519.SH"]}}
    assert resolve_universe_symbols(cfg, as_of="2026-06-14") == ["600519.SH"]


def test_resolve_universe_symbols_legacy_symbols_fallback():
    cfg = {"symbols": ["000001.SZ", "600519.SH"]}
    assert resolve_universe_symbols(cfg, as_of="2026-06-14") == ["000001.SZ", "600519.SH"]
