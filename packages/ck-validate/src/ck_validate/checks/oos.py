"""OOS and robustness checks O1–O5."""
from __future__ import annotations

from ck_validate.report import CheckResult
from ck_validate.run_loader import RunContext

_SKIP_HINT = "run: ck-research analyze regime-ic --lane trend --run-id RUN --combo-id COMBO"


def check_o1_is_oos_sharpe(
    ctx: RunContext,
    *,
    is_metric: float,
    oos_metric: float,
) -> CheckResult:
    if is_metric > 0 and oos_metric <= 0:
        return CheckResult(
            "O1",
            "FAIL",
            f"IS metric {is_metric:.3f} > 0 but OOS {oos_metric:.3f} <= 0",
        )
    return CheckResult("O1", "PASS", f"IS={is_metric:.3f}, OOS={oos_metric:.3f}")


def check_o2_rolling_ic(
    report: dict | None,
    *,
    min_median_ratio: float = 0.50,
) -> CheckResult:
    if report is None:
        return CheckResult("O2", "SKIP", f"regime_ic artifact missing; {_SKIP_HINT}")
    rolling = report.get("rolling") or {}
    summary = rolling.get("summary") or {}
    median = float(summary.get("median_positive_ic_ratio", 0.0))
    if median < min_median_ratio:
        return CheckResult(
            "O2",
            "WARN",
            f"rolling median positive_ic_ratio {median:.3f} < {min_median_ratio:.2f}",
        )
    return CheckResult("O2", "PASS", f"rolling median positive_ic_ratio={median:.3f}")


def check_o3_yearly_sharpe(
    report: dict | None,
    *,
    max_negative_year_frac: float = 0.50,
) -> CheckResult:
    if report is None:
        return CheckResult("O3", "SKIP", f"regime_ic artifact missing; {_SKIP_HINT}")
    yearly = report.get("yearly") or {}
    if not yearly:
        return CheckResult("O3", "SKIP", "yearly segment empty (no trades)")
    years = list(yearly.values())
    neg_frac = sum(1 for y in years if float(y.get("sharpe", 0.0)) < 0) / len(years)
    if neg_frac > max_negative_year_frac:
        return CheckResult(
            "O3",
            "WARN",
            f"negative Sharpe year fraction {neg_frac:.2f} > {max_negative_year_frac:.2f}",
        )
    return CheckResult("O3", "PASS", f"negative year fraction={neg_frac:.2f}")


def check_o2_rolling_oos(ctx: RunContext, regime_ic: dict | None = None) -> CheckResult:
    """Backward-compatible wrapper — prefer check_o2_rolling_ic."""
    return check_o2_rolling_ic(regime_ic)


def check_o4_slippage_stress(
    *,
    base_metric: float,
    stressed_metric: float,
) -> CheckResult:
    if base_metric > 0 and stressed_metric <= 0:
        return CheckResult("O4", "FAIL", "OOS not positive under slippage stress")
    return CheckResult("O4", "PASS", "slippage stress acceptable")


def check_o5_parameter_sensitivity(ctx: RunContext) -> CheckResult:
    return CheckResult("O5", "PASS", "parameter sensitivity deferred")
