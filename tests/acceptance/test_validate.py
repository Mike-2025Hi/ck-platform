"""Validate acceptance re-exports VA1–VA4."""
from ck_validate.checks.data import check_d1_nan_signals
from ck_validate.checks.lookahead import check_l1_lag_sharpe_drop
from ck_validate.checks.st import check_s1_st_trades
from ck_validate.checks.trades import check_t1_limit_violations


def test_va_checks_are_importable():
    assert check_t1_limit_violations
    assert check_d1_nan_signals
    assert check_s1_st_trades
    assert check_l1_lag_sharpe_drop
