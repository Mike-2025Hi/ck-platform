"""Provisional warehouse vs source diff (R-18)."""
from __future__ import annotations

import pandas as pd

from ck_validate.report import CheckResult


def check_provisional_baostock_diff(
    warehouse: pd.DataFrame,
    source: pd.DataFrame,
    *,
    max_close_drift_pct: float = 0.01,
) -> CheckResult:
    if warehouse.empty or source.empty:
        return CheckResult("R18", "WARN", "empty warehouse or source frame")
    keys = ["date", "symbol"]
    merged = warehouse.merge(source, on=keys, suffixes=("_wh", "_src"), how="inner")
    if merged.empty:
        return CheckResult("R18", "WARN", "no overlapping rows")
    drift = (merged["close_wh"].astype(float) - merged["close_src"].astype(float)).abs()
    base = merged["close_src"].astype(float).replace(0, pd.NA)
    pct = (drift / base).max()
    if pd.isna(pct) or pct <= max_close_drift_pct:
        return CheckResult("R18", "PASS", f"max_close_drift={pct:.4%}")
    return CheckResult("R18", "FAIL", f"max_close_drift={pct:.4%} > {max_close_drift_pct:.2%}")
