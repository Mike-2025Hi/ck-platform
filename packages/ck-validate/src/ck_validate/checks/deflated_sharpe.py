"""Deflated Sharpe (O6) — Bailey/López de Prado p-value scaling."""
from __future__ import annotations

import math
from statistics import NormalDist

from ck_validate.report import CheckResult


def deflated_sharpe(
    observed_sharpe: float,
    n_trials: int,
    *,
    sharpe_std: float = 1.0,
    T: int = 252,
) -> float:
    """Deflated Sharpe accounting for multiple testing (≥ 0)."""
    if observed_sharpe <= 0 or n_trials <= 0:
        return 0.0

    p_threshold = 1.0 - 1.0 / max(n_trials, 1)
    expected_max = sharpe_std * _norm_ppf(p_threshold)

    if observed_sharpe <= expected_max:
        return 0.0

    z_score = (observed_sharpe - expected_max) * math.sqrt(max(T - 1, 1))
    p_value = _norm_sf(z_score)

    deflated = observed_sharpe * (1.0 - p_value)
    return max(0.0, deflated)


def _norm_ppf(p: float) -> float:
    if p <= 0.0:
        return float("-inf")
    if p >= 1.0:
        return float("inf")
    return NormalDist().inv_cdf(p)


def _norm_sf(x: float) -> float:
    return 1.0 - NormalDist().cdf(x)


def check_o6_deflated_sharpe(
    *,
    best_sharpe: float,
    n_trials: int,
    threshold: float = 0.0,
) -> CheckResult:
    ds = deflated_sharpe(best_sharpe, n_trials)
    if ds < threshold:
        return CheckResult(
            "O6",
            "FAIL",
            f"deflated_sharpe={ds:.3f} < {threshold} (n_trials={n_trials})",
        )
    return CheckResult(
        "O6",
        "PASS",
        f"deflated_sharpe={ds:.3f} (n_trials={n_trials})",
    )
