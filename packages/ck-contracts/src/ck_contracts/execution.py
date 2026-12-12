from __future__ import annotations

import hashlib
import json

import numpy as np

EXECUTION_RULES_VERSION = "1.0.0"


def is_signal_valid(value: float) -> bool:
    return bool(np.isfinite(value))


def is_tradable(
    side: str,
    *,
    limit_status: str = "normal",
    is_st: bool = False,
    is_corrupt: bool = False,
    exclude_st: bool = True,
    buy_date: str | None = None,
    trade_date: str | None = None,
    ask1: float = 0.0,
    bid1: float = 0.0,
) -> tuple[bool, str]:
    """A-share hard guards shared by research and sim (L2)."""
    side = side.lower().strip()
    if is_corrupt:
        return False, "corrupt_bar"
    if exclude_st and is_st:
        return False, "st_excluded"
    if limit_status == "suspended":
        return False, "suspended"
    if side == "buy":
        if limit_status == "limit_up":
            return False, "limit_up"
        if ask1 <= 0 and limit_status == "limit_up":
            return False, "limit_up"
    if side == "sell":
        if limit_status == "limit_down":
            return False, "limit_down"
        if bid1 <= 0 and limit_status == "limit_down":
            return False, "limit_down"
        if buy_date and trade_date and buy_date == trade_date:
            return False, "t_plus_1"
    return True, "ok"


def round_lot_shares(cash: float, price: float, *, lot_size: int = 100) -> int:
    if not np.isfinite(price) or price <= 0 or cash <= 0:
        return 0
    shares = int(cash / price / lot_size) * lot_size
    return max(shares, 0)


def execute_trade(
    side: str,
    shares: int,
    *,
    close: float,
    ask1: float = 0.0,
    bid1: float = 0.0,
    use_bid_ask: bool = False,
    commission_rate: float = 0.0003,
    slippage_rate: float = 0.001,
    min_commission: float = 5.0,
) -> tuple[float, float, float]:
    """Return (exec_price, gross_value, commission)."""
    side = side.lower().strip()
    if shares <= 0 or not np.isfinite(close) or close <= 0:
        return 0.0, 0.0, 0.0

    if use_bid_ask:
        if side == "buy":
            base = ask1 if ask1 > 0 else close
            exec_price = min(base * (1 + slippage_rate), close * 1.05)
        else:
            base = bid1 if bid1 > 0 else close
            exec_price = max(base * (1 - slippage_rate), close * 0.95)
    else:
        exec_price = close * (1 + slippage_rate) if side == "buy" else close * (1 - slippage_rate)

    gross = shares * exec_price
    commission = max(gross * commission_rate, min_commission)
    return round(exec_price, 2), round(gross, 2), round(commission, 2)


def cap_by_depth(
    side: str,
    shares: int,
    *,
    ask1_vol: int = 0,
    bid1_vol: int = 0,
    lot_size: int = 100,
) -> int:
    """Partial fill cap (R-12): limit size by top-of-book volume."""
    if shares <= 0:
        return 0
    side = side.lower().strip()
    if side == "buy" and ask1_vol > 0:
        return min(shares, int(ask1_vol // lot_size) * lot_size)
    if side == "sell" and bid1_vol > 0:
        return min(shares, int(bid1_vol // lot_size) * lot_size)
    return shares


def execution_rules_hash() -> str:
    payload = {
        "version": EXECUTION_RULES_VERSION,
        "commission_rate": 0.0003,
        "slippage_rate": 0.001,
        "min_commission": 5.0,
        "lot_size": 100,
        "rules": ["limit_up_no_buy", "limit_down_no_sell", "t_plus_1", "st_exclude", "nan_signal"],
    }
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]
