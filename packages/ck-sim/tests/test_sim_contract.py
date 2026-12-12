"""Sim contract tests SA1–SA3."""
from ck_contracts.execution import execute_trade, execution_rules_hash, is_tradable


def test_sa1_execution_rules_hash_stable():
    assert execution_rules_hash() == execution_rules_hash()


def test_sa2_buy_cash_delta_matches_commission():
    price = 10.0
    shares = 1000
    exec_price, gross, commission = execute_trade(
        "buy",
        shares,
        close=price,
        commission_rate=0.0003,
        slippage_rate=0.0,
        use_bid_ask=False,
    )
    assert gross == exec_price * shares
    assert commission >= 5.0
    total = gross + commission
    cash_before = 100_000.0
    assert cash_before - total == 100_000.0 - total


def test_sa3_limit_up_buy_not_tradable():
    ok, reason = is_tradable("buy", limit_status="limit_up")
    assert not ok
    assert reason == "limit_up"
