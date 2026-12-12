"""O6 deflated Sharpe unit tests."""
from ck_validate.checks.deflated_sharpe import check_o6_deflated_sharpe, deflated_sharpe


def test_single_trial_no_deflation():
    result = deflated_sharpe(1.0, 1)
    assert result > 0.8


def test_many_trials_significant_deflation():
    result = deflated_sharpe(1.0, 10000)
    assert result < 0.6


def test_high_sharpe_survives_deflation():
    result = deflated_sharpe(3.0, 100)
    assert result > 1.0


def test_negative_sharpe_zero_deflated():
    assert deflated_sharpe(-0.5, 10) == 0.0


def test_zero_sharpe_zero_deflated():
    assert deflated_sharpe(0.0, 10) == 0.0


def test_deflated_sharpe_never_negative():
    assert deflated_sharpe(0.1, 10000) >= 0.0


def test_increasing_trials_decreases_deflated():
    r100 = deflated_sharpe(1.5, 100)
    r1000 = deflated_sharpe(1.5, 1000)
    assert r1000 <= r100


def test_deflated_sharpe_decreases_with_trials():
    single = deflated_sharpe(1.5, 1)
    many = deflated_sharpe(1.5, 100)
    assert single > many


def test_o6_fails_when_deflated_below_threshold():
    result = check_o6_deflated_sharpe(best_sharpe=0.2, n_trials=500, threshold=0.01)
    assert result.status == "FAIL"
    assert result.id == "O6"


def test_o6_passes_for_strong_sharpe():
    result = check_o6_deflated_sharpe(best_sharpe=3.0, n_trials=10, threshold=0.0)
    assert result.status == "PASS"
    assert result.id == "O6"


def test_o6_result_is_check_result():
    result = check_o6_deflated_sharpe(best_sharpe=2.0, n_trials=10, threshold=0.5)
    assert result.id == "O6"
    assert result.status in ("PASS", "FAIL")
    assert result.detail
