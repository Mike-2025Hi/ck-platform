"""Regime stability checks RS1/RS2."""
from __future__ import annotations

from ck_validate.report import CheckResult

_SKIP_HINT = "run: ck-research analyze regime-ic --lane trend --run-id RUN --combo-id COMBO"


def check_rs1_regime_ic_mean(
    report: dict | None,
    *,
    min_days: int = 60,
) -> CheckResult:
    if report is None:
        return CheckResult("RS1", "SKIP", f"regime_ic artifact missing; {_SKIP_HINT}")
    by_regime = report.get("by_regime") or {}
    offenders: list[str] = []
    for label, stats in by_regime.items():
        ic_mean = float(stats.get("ic_mean", 0.0))
        n_days = int(stats.get("n_days", 0))
        if ic_mean < 0 and n_days >= min_days:
            offenders.append(f"{label}(ic_mean={ic_mean:.3f},n={n_days})")
    if offenders:
        return CheckResult(
            "RS1",
            "WARN",
            f"negative ic_mean in regime buckets: {', '.join(offenders)}",
        )
    return CheckResult("RS1", "PASS", "all regime buckets ic_mean >= 0 or n_days < threshold")


def check_rs2_overall_positive_ratio(
    report: dict | None,
    *,
    min_ratio: float = 0.52,
) -> CheckResult:
    if report is None:
        return CheckResult("RS2", "SKIP", f"regime_ic artifact missing; {_SKIP_HINT}")
    overall = report.get("overall") or {}
    ratio = float(overall.get("positive_ic_ratio", 0.0))
    if ratio < min_ratio:
        return CheckResult(
            "RS2",
            "WARN",
            f"overall positive_ic_ratio {ratio:.3f} < {min_ratio:.2f}",
        )
    return CheckResult("RS2", "PASS", f"overall positive_ic_ratio={ratio:.3f}")
