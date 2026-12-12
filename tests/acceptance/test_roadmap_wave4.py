"""Wave 4 acceptance RB7."""
from ck_validate.checks.pit import check_p1_pit_as_of


def test_rb7_pit_gate():
    assert check_p1_pit_as_of(signal_date="2024-01-10", as_of_date="2024-01-09").status == "PASS"
    assert check_p1_pit_as_of(signal_date="2024-01-09", as_of_date="2024-01-10").status == "FAIL"
