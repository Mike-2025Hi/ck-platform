from ck_contracts.execution import execution_rules_hash, is_signal_valid, is_tradable


def test_limit_up_blocks_buy():
    ok, reason = is_tradable("buy", limit_status="limit_up", is_st=False, is_corrupt=False)
    assert ok is False
    assert "limit_up" in reason


def test_nan_signal_not_rankable():
    assert is_signal_valid(float("nan")) is False


def test_rules_hash_stable():
    h1 = execution_rules_hash()
    h2 = execution_rules_hash()
    assert h1 == h2


def test_t_plus_1_blocks_sell():
    ok, reason = is_tradable(
        "sell",
        buy_date="2024-01-02",
        trade_date="2024-01-02",
    )
    assert ok is False
    assert reason == "t_plus_1"
