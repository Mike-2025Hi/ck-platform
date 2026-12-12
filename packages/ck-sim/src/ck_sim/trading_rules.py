"""Quant-aligned weekly signal trade gates."""
from __future__ import annotations

from datetime import datetime

from ck_sim.account import SimAccount

_WEEKLY_ALIASES = frozenset({"weekly", "weekly_quant"})


def _resolve_freq(config_or_freq: str) -> str:
    freq = config_or_freq.strip().lower()
    if freq in _WEEKLY_ALIASES:
        return "weekly"
    return freq


def should_run_signal_trades(
    account: SimAccount,
    now: datetime,
    freq: str,
) -> tuple[bool, bool, str]:
    """Return (can_buy, can_sell, reason).

    Stop-loss / take-profit are not gated by this function.
    """
    freq = _resolve_freq(freq)
    today = now.strftime("%Y-%m-%d")

    if freq == "intraday":
        return True, True, ""

    already_bought_today = account.last_signal_buy_date == today
    already_sold_today = account.last_signal_sell_date == today

    if freq == "daily":
        can_buy = not already_bought_today
        can_sell = not already_sold_today
        reason = "今日已执行信号调仓" if (already_bought_today or already_sold_today) else ""
        return can_buy, can_sell, reason

    if freq == "weekly":
        can_buy = not already_bought_today
        if now.weekday() != 0:
            return can_buy, False, "非周一（信号卖出仅在周一评估）"
        if already_sold_today:
            return False, False, "本周一已执行信号评估"
        can_sell = not already_sold_today
        return can_buy, can_sell, ""

    can_buy = not already_bought_today
    can_sell = not already_sold_today
    reason = "今日已执行信号调仓" if (already_bought_today or already_sold_today) else ""
    return can_buy, can_sell, reason
