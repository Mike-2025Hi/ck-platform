"""O7 Benjamini-Hochberg FDR correction (R-06)."""
from __future__ import annotations

from ck_validate.report import CheckResult


def bh_fdr_threshold(p_values: list[float], q: float = 0.05) -> float | None:
    """Return largest p-value passing BH at FDR level q, or None."""
    n = len(p_values)
    if n == 0:
        return None
    sorted_p = sorted(p_values)
    for i, p in enumerate(sorted_p, 1):
        threshold = (i / n) * q
        if p > threshold:
            return sorted_p[i - 2] if i > 1 else None
    return sorted_p[-1]


def check_bh_fdr(
    p_values: list[float],
    *,
    n_significant_threshold: int = 1,
    q: float = 0.05,
) -> CheckResult:
    """O7: require enough combos survive BH-FDR after grid search."""
    if not p_values:
        return CheckResult("O7", "WARN", "no p-values to test")
    threshold = bh_fdr_threshold(p_values, q=q)
    n_significant = sum(1 for p in p_values if threshold is not None and p <= threshold)
    if n_significant >= n_significant_threshold:
        return CheckResult(
            "O7",
            "PASS",
            f"{n_significant}/{len(p_values)} significant after BH-FDR "
            f"(q={q}, threshold={threshold})",
        )
    return CheckResult(
        "O7",
        "FAIL",
        f"only {n_significant}/{len(p_values)} significant after BH-FDR "
        f"(need >={n_significant_threshold}, q={q})",
    )
