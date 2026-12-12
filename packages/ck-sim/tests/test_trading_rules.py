"""Weekly quant signal trade gate tests (SIM-A2/A3)."""
from datetime import datetime

from ck_sim.account import SimAccount
from ck_sim.trading_rules import should_run_signal_trades


def test_weekly_tuesday_buy_allowed_sell_blocked():
    acct = SimAccount("trend_main", 100_000, 100_000)
    now = datetime(2026, 6, 16, 10, 0, 0)  # Tuesday
    can_buy, can_sell, _ = should_run_signal_trades(acct, now, "weekly")
    assert can_buy is True
    assert can_sell is False


def test_weekly_monday_both_allowed():
    acct = SimAccount("trend_main", 100_000, 100_000)
    now = datetime(2026, 6, 15, 10, 0, 0)  # Monday
    can_buy, can_sell, _ = should_run_signal_trades(acct, now, "weekly")
    assert can_buy is True
    assert can_sell is True


def test_weekly_monday_already_sold_today_blocks():
    acct = SimAccount(
        "trend_main",
        100_000,
        100_000,
        last_signal_sell_date="2026-06-15",
    )
    now = datetime(2026, 6, 15, 14, 0, 0)
    can_buy, can_sell, reason = should_run_signal_trades(acct, now, "weekly")
    assert can_buy is False
    assert can_sell is False
    assert "周一" in reason or "Monday" in reason or "已执行" in reason
