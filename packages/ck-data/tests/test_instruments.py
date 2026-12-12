"""Instrument master tests."""
import pandas as pd

from ck_data.instruments import build_instruments_from_daily


def test_build_instruments_from_daily():
    daily = pd.DataFrame([
        {"symbol": "600519.SH", "date": "2024-01-02", "close": 1.0, "_is_st": False},
        {"symbol": "600519.SH", "date": "2024-01-03", "close": 1.1, "_is_st": False},
    ])
    out = build_instruments_from_daily(daily)
    assert len(out) == 1
    assert out.iloc[0]["symbol"] == "600519.SH"
    assert out.iloc[0]["board"] == "MAIN"
