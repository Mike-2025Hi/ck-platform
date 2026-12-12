import pandas as pd
import pytest

from ck_research.worker import BacktestWorker


def test_compute_factors_raises_on_unknown():
    worker = BacktestWorker()
    rows = []
    for i in range(30):
        rows.append({
            "date": f"2024-01-{i % 28 + 1:02d}",
            "symbol": "600519.SH",
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0 + i * 0.1,
            "volume": 1e6,
        })
    df = pd.DataFrame(rows)
    with pytest.raises(ValueError, match="unknown factor"):
        worker.compute_factors(["not_a_factor"], df)
