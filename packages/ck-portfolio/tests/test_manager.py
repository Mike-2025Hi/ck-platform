"""Portfolio risk manager tests."""
from ck_portfolio import RiskManager, RiskConfig


def test_blocks_oversized_position():
    mgr = RiskManager(RiskConfig(max_position_pct=0.20))
    mgr.update_context(total_equity=100_000, positions={})
    ok, reason = mgr.allow_order("600519.SH", "buy", 3000, 10.0)
    assert not ok
    assert reason == "position_limit"


def test_allows_small_order():
    mgr = RiskManager(RiskConfig(max_position_pct=0.20))
    mgr.update_context(total_equity=100_000, positions={})
    ok, _ = mgr.allow_order("600519.SH", "buy", 100, 10.0)
    assert ok
