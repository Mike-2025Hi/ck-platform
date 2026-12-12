"""PIT fundamentals check P1 (R-16)."""
from __future__ import annotations

from ck_validate.report import CheckResult


def check_p1_pit_as_of(
    *,
    signal_date: str,
    as_of_date: str | None,
    field_name: str = "pe_ttm",
) -> CheckResult:
    if as_of_date is None or not str(as_of_date).strip():
        return CheckResult("P1", "WARN", f"missing as_of for {field_name}")
    if str(as_of_date)[:10] <= str(signal_date)[:10]:
        return CheckResult(
            "P1",
            "PASS",
            f"{field_name} as_of={as_of_date} <= signal={signal_date}",
        )
    return CheckResult(
        "P1",
        "FAIL",
        f"{field_name} as_of={as_of_date} > signal={signal_date} (lookahead)",
    )
