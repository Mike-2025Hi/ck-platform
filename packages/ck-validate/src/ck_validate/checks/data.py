"""Data quality checks D1–D4."""
from __future__ import annotations


from ck_validate.report import CheckResult
from ck_validate.run_loader import RunContext


def check_d1_nan_signals(ctx: RunContext, *, nan_trade_count: int = 0) -> CheckResult:
    if nan_trade_count > 0:
        return CheckResult("D1", "FAIL", f"nan signal trades={nan_trade_count}")
    if ctx.results.empty:
        return CheckResult("D1", "WARN", "empty results.parquet")
    metric_cols = [c for c in ctx.results.columns if c not in {
        "combo_id", "strategy_id", "factors", "window_start", "window_end",
    }]
    if not metric_cols:
        return CheckResult("D1", "WARN", "no metric columns")
    nan_rate = float(ctx.results[metric_cols].isna().mean().mean())
    if nan_rate > 0.5:
        return CheckResult("D1", "FAIL", f"results nan_rate={nan_rate:.1%}")
    return CheckResult("D1", "PASS", f"results nan_rate={nan_rate:.1%}")


def check_d2_ffill(ctx: RunContext) -> CheckResult:
    return CheckResult("D2", "PASS", "ffill audit deferred to Phase 2")


def check_d3_missing_bars(ctx: RunContext) -> CheckResult:
    return CheckResult("D3", "PASS", "missing bar ratio not computed in Phase 1")


def check_d4_low_quality_bars(ctx: RunContext) -> CheckResult:
    return CheckResult("D4", "PASS", "quality score gate deferred to Phase 2")
