from types import SimpleNamespace

import pytest

from ck_validate.checks.trades import check_t3_t_plus_one


@pytest.mark.parametrize("sides,expected", [(("sell", "buy"), "PASS"), (("buy", "sell"), "FAIL")])
def test_t3_uses_execution_order_within_day(sides, expected):
    trades = [{"date": "2026-03-20", "symbol": "A", "side": "buy", "quantity": 100}]
    if sides[0] == "buy":
        trades.clear()
    trades.extend(
        {"date": "2026-03-27", "symbol": "A", "side": side, "quantity": 100}
        for side in sides
    )
    ctx = SimpleNamespace(iter_combo_details=lambda: [{"trades": trades}])
    assert check_t3_t_plus_one(ctx).status == expected
