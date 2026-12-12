"""P1 PIT check tests (RB7)."""
from ck_validate.checks.pit import check_p1_pit_as_of


def test_rb7_p1_passes_when_as_of_before_signal():
    result = check_p1_pit_as_of(signal_date="2024-06-15", as_of_date="2024-06-10")
    assert result.status == "PASS"
    assert result.id == "P1"


def test_rb7_p1_fails_on_lookahead():
    result = check_p1_pit_as_of(signal_date="2024-06-10", as_of_date="2024-06-15")
    assert result.status == "FAIL"
