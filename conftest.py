"""Fictional OHLCV bars generated in memory for factor parity tests."""
import numpy as np
import pandas as pd
import pytest


@pytest.fixture
def synthetic_bars():
    days = pd.bdate_range("2020-01-01", "2020-02-28")
    i = np.arange(len(days))
    frames = []
    for idx in range(3):
        close = 20 + idx + i * 0.1 + np.sin(i + idx)
        frames.append(pd.DataFrame({
            "date": days, "symbol": f"TEST{idx}", "open": close - 0.1,
            "high": close + 1, "low": close - 1, "close": close,
            "volume": 10000 + i * (idx + 1), "amount": close * 10000,
            "_is_st": False, "_is_corrupt": False, "_limit_status": "normal",
        }))
    return pd.concat(frames, ignore_index=True)
