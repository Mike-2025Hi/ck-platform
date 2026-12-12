"""Partial fill depth cap tests (R-12)."""
from ck_contracts.execution import cap_by_depth


def test_cap_by_depth_limits_buy_to_ask1_vol():
    assert cap_by_depth("buy", 1000, ask1_vol=250) == 200


def test_cap_by_depth_no_cap_when_depth_missing():
    assert cap_by_depth("buy", 1000, ask1_vol=0) == 1000
