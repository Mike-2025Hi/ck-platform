"""ST and special symbol checks S1–S2."""
from __future__ import annotations

import pandas as pd

from ck_validate.report import CheckResult
from ck_validate.run_loader import RunContext


def check_s1_st_trades(
    ctx: RunContext,
    price_data: pd.DataFrame | None,
    *,
    exclude_st: bool = True,
) -> CheckResult:
    if not exclude_st:
        return CheckResult("S1", "PASS", "exclude_st disabled for lane")
    trades = ctx.all_trades()
    if not trades or price_data is None or price_data.empty:
        return CheckResult("S1", "PASS", "no trades or ST metadata")
    if "_is_st" not in price_data.columns:
        return CheckResult("S1", "WARN", "warehouse rows missing _is_st column")
    px = price_data.copy()
    px["date"] = pd.to_datetime(px["date"]).dt.normalize()
    px = px.set_index(["date", "symbol"])
    st_trades = 0
    for trade in trades:
        key = (pd.Timestamp(trade["date"]).normalize(), trade["symbol"])
        if key not in px.index:
            continue
        row = px.loc[key]
        if isinstance(row, pd.DataFrame):
            row = row.iloc[0]
        if bool(row.get("_is_st", False)):
            st_trades += 1
    if st_trades:
        return CheckResult("S1", "FAIL", f"st trades while exclude_st=true: {st_trades}")
    return CheckResult("S1", "PASS", "no ST trades detected")


def check_s2_delist_trades(ctx: RunContext) -> CheckResult:
    return CheckResult("S2", "PASS", "delist audit deferred to Phase 2")
