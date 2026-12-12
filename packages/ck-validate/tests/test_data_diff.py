"""Data diff check tests."""
import pandas as pd

from ck_validate.checks.data_diff import check_provisional_baostock_diff


def test_r18_passes_when_close_matches():
    wh = pd.DataFrame([{"date": "2024-01-02", "symbol": "600519.SH", "close": 10.0}])
    src = pd.DataFrame([{"date": "2024-01-02", "symbol": "600519.SH", "close": 10.01}])
    result = check_provisional_baostock_diff(wh, src, max_close_drift_pct=0.02)
    assert result.status == "PASS"
