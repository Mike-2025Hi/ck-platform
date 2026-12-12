"""Trade compliance checks T1–T4."""
from __future__ import annotations

import pandas as pd

from ck_validate.report import CheckResult
from ck_validate.run_loader import RunContext


def _price_index(price_data: pd.DataFrame) -> pd.DataFrame:
    px = price_data.copy()
    px["date"] = pd.to_datetime(px["date"]).dt.normalize()
    return px.set_index(["date", "symbol"])


def check_t1_limit_violations(ctx: RunContext, price_data: pd.DataFrame | None) -> CheckResult:
    trades = ctx.all_trades()
    if not trades or price_data is None or price_data.empty:
        return CheckResult("T1", "PASS", "no trades or price data to audit")
    px = _price_index(price_data)
    limit_up_buys = 0
    limit_down_sells = 0
    for trade in trades:
        key = (pd.Timestamp(trade["date"]).normalize(), trade["symbol"])
        if key not in px.index:
            continue
        row = px.loc[key]
        if isinstance(row, pd.DataFrame):
            row = row.iloc[0]
        status = str(row.get("_limit_status", "normal"))
        if trade.get("side") == "buy" and status == "limit_up":
            limit_up_buys += 1
        if trade.get("side") == "sell" and status == "limit_down":
            limit_down_sells += 1
    violations = limit_up_buys + limit_down_sells
    if violations:
        return CheckResult(
            "T1",
            "FAIL",
            f"limit violations: limit_up_buys={limit_up_buys}, limit_down_sells={limit_down_sells}",
        )
    return CheckResult("T1", "PASS", f"audited {len(trades)} trades")


def check_t2_suspended_trades(ctx: RunContext, price_data: pd.DataFrame | None) -> CheckResult:
    trades = ctx.all_trades()
    if not trades or price_data is None or price_data.empty:
        return CheckResult("T2", "PASS", "no trades or price data to audit")
    px = _price_index(price_data)
    suspended = 0
    for trade in trades:
        key = (pd.Timestamp(trade["date"]).normalize(), trade["symbol"])
        if key not in px.index:
            continue
        row = px.loc[key]
        if isinstance(row, pd.DataFrame):
            row = row.iloc[0]
        if str(row.get("_limit_status", "normal")) == "suspended":
            suspended += 1
    if suspended:
        return CheckResult("T2", "FAIL", f"suspended-day trades={suspended}")
    return CheckResult("T2", "PASS", "no suspended-day trades")


def check_t3_t_plus_one(ctx: RunContext) -> CheckResult:
    violations = 0
    for detail in ctx.iter_combo_details():
        holdings: dict[str, str] = {}
        # Preserve the execution sequence within a day, including sell-then-rebuy.
        for trade in sorted(detail.get("trades", []), key=lambda t: t["date"]):
            sym = trade["symbol"]
            day = str(trade["date"])
            if trade.get("side") == "buy":
                holdings[sym] = day
            elif trade.get("side") == "sell" and holdings.get(sym) == day:
                violations += 1
                holdings.pop(sym, None)
            elif trade.get("side") == "sell":
                holdings.pop(sym, None)
    if violations:
        return CheckResult("T3", "FAIL", f"t_plus_one violations={violations}")
    return CheckResult("T3", "PASS", "no same-day sell after buy")


def check_t4_commission_applied(ctx: RunContext) -> CheckResult:
    trades = ctx.all_trades()
    if not trades:
        return CheckResult("T4", "PASS", "no trades")
    missing = sum(1 for t in trades if float(t.get("commission", 0) or 0) <= 0)
    if missing:
        return CheckResult("T4", "FAIL", f"trades without commission={missing}")
    return CheckResult("T4", "PASS", "commission applied on all trades")
