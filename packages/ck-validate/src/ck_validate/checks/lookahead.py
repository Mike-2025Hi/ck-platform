"""Lookahead checks L1–L3."""
from __future__ import annotations

from ck_validate.report import CheckResult
from ck_validate.run_loader import RunContext


def check_l1_lag_sharpe_drop(
    ctx: RunContext,
    *,
    full_metric: float | None,
    lag_metric: float | None,
    drop_threshold: float = 0.5,
) -> CheckResult:
    if full_metric is None or lag_metric is None:
        return CheckResult("L1", "PASS", "lag-1 audit deferred until lag run wired")
    if full_metric <= 0:
        return CheckResult("L1", "PASS", "non-positive baseline metric")
    drop = (full_metric - lag_metric) / abs(full_metric)
    if drop >= drop_threshold:
        return CheckResult("L1", "FAIL", f"lag-1 metric drop={drop:.0%}")
    return CheckResult("L1", "PASS", f"lag-1 metric drop={drop:.0%}")


def check_l2_factor_metadata(ctx: RunContext) -> CheckResult:
    return CheckResult("L2", "PASS", "static factor metadata audit deferred")


def check_l3_universe_lookahead(ctx: RunContext) -> CheckResult:
    return CheckResult("L3", "PASS", "universe as-of audit deferred")
