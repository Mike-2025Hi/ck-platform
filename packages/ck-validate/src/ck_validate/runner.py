"""Audit orchestration."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from ck_contracts.config_loader import load_yaml
from ck_contracts.logging import setup_service_logging
from ck_contracts.paths import StoragePaths, resolve_local_path
from loguru import logger

from ck_validate.checks.bh_fdr import check_bh_fdr
from ck_validate.checks.data import check_d1_nan_signals, check_d2_ffill, check_d3_missing_bars, check_d4_low_quality_bars
from ck_validate.checks.deflated_sharpe import check_o6_deflated_sharpe
from ck_validate.checks.lookahead import check_l1_lag_sharpe_drop, check_l2_factor_metadata, check_l3_universe_lookahead
from ck_validate.checks.oos import (
    check_o1_is_oos_sharpe,
    check_o2_rolling_ic,
    check_o3_yearly_sharpe,
    check_o4_slippage_stress,
    check_o5_parameter_sensitivity,
)
from ck_validate.checks.regime import check_rs1_regime_ic_mean, check_rs2_overall_positive_ratio
from ck_validate.checks.st import check_s1_st_trades, check_s2_delist_trades
from ck_validate.checks.trades import (
    check_t1_limit_violations,
    check_t2_suspended_trades,
    check_t3_t_plus_one,
    check_t4_commission_applied,
)
from ck_validate.report import AuditReport, render_summary_html, _regime_ic_high_low
from ck_validate.run_loader import RunContext, RunLoader


def project_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "config" / "storage.yaml").exists():
            return parent
    return Path.cwd()


def load_lane_config(lane_id: str) -> dict:
    path = project_root() / "config" / "research" / "lanes" / lane_id / "lane.yaml"
    return load_yaml(path)


def load_validate_defaults() -> dict:
    path = project_root() / "config" / "validate" / "defaults.yaml"
    return load_yaml(path)


def load_price_data_for_run(ctx: RunContext) -> pd.DataFrame | None:
    start = ctx.manifest.get("window_start")
    end = ctx.manifest.get("window_end")
    if not start or not end:
        return None
    try:
        from ck_data.warehouse import WarehouseReader

        reader = WarehouseReader()
        symbols = set()
        for trade in ctx.all_trades():
            symbols.add(trade["symbol"])
        if not symbols:
            return None
        raw = reader.load_daily_extended(sorted(symbols), start, end)
        if raw.empty:
            return raw
        from ck_data.cleaner import DataCleaner

        return DataCleaner().process(raw)
    except Exception as exc:
        logger.warning(f"price load skipped: {exc}")
        return None


def load_regime_stability_thresholds() -> dict:
    path = project_root() / "config" / "validate" / "regime_stability.yaml"
    if path.exists():
        return load_yaml(path)
    return {}


def run_checks(
    ctx: RunContext,
    *,
    price_data: pd.DataFrame | None = None,
    lane_config: dict | None = None,
    audit_options: dict | None = None,
) -> AuditReport:
    lane_config = lane_config or {}
    opts = audit_options or {}
    px = price_data if price_data is not None else load_price_data_for_run(ctx)
    exclude_st = lane_config.get("universe", {}).get("exclude_st", True)

    regime_thresholds = load_regime_stability_thresholds()
    best_combo = ctx.best_combo_id()
    regime_ic = ctx.load_regime_ic(best_combo) if best_combo else None

    checks = [
        check_t1_limit_violations(ctx, px),
        check_t2_suspended_trades(ctx, px),
        check_t3_t_plus_one(ctx),
        check_t4_commission_applied(ctx),
        check_d1_nan_signals(ctx, nan_trade_count=int(opts.get("nan_trade_count", 0))),
        check_d2_ffill(ctx),
        check_d3_missing_bars(ctx),
        check_d4_low_quality_bars(ctx),
        check_s1_st_trades(ctx, px, exclude_st=exclude_st),
        check_s2_delist_trades(ctx),
        check_l1_lag_sharpe_drop(
            ctx,
            full_metric=opts.get("full_metric"),
            lag_metric=opts.get("lag_metric"),
            drop_threshold=float(opts.get("lag_drop_threshold", 0.5)),
        ),
        check_l2_factor_metadata(ctx),
        check_l3_universe_lookahead(ctx),
        check_o1_is_oos_sharpe(
            ctx,
            is_metric=float(opts.get("is_metric", 0.1)),
            oos_metric=float(opts.get("oos_metric", 0.05)),
        ),
        check_o2_rolling_ic(
            regime_ic,
            min_median_ratio=float(
                regime_thresholds.get("o2_min_median_positive_ic_ratio", 0.50)
            ),
        ),
        check_o3_yearly_sharpe(
            regime_ic,
            max_negative_year_frac=float(
                regime_thresholds.get("o3_max_negative_year_frac", 0.50)
            ),
        ),
        check_rs1_regime_ic_mean(
            regime_ic,
            min_days=int(regime_thresholds.get("rs1_min_days", 60)),
        ),
        check_rs2_overall_positive_ratio(
            regime_ic,
            min_ratio=float(regime_thresholds.get("rs2_min_positive_ic_ratio", 0.52)),
        ),
        check_o4_slippage_stress(
            base_metric=float(opts.get("oos_metric", 0.05)),
            stressed_metric=float(opts.get("stressed_metric", 0.02)),
        ),
        check_o5_parameter_sensitivity(ctx),
    ]

    n_trials = int(ctx.manifest.get("n_combos") or len(ctx.results) or 1)
    best_sharpe = float(opts.get("best_sharpe", 0.0))
    if not opts.get("skip_o6", False):
        metric_col = "total_return" if "total_return" in ctx.results.columns else None
        if metric_col and not ctx.results.empty:
            best_sharpe = float(ctx.results[metric_col].max())
        checks.append(check_o6_deflated_sharpe(best_sharpe=best_sharpe, n_trials=n_trials))

    if not opts.get("skip_o7", False):
        p_values = opts.get("p_values")
        if p_values is None and "p_value" in ctx.results.columns:
            p_values = ctx.results["p_value"].dropna().tolist()
        if p_values is not None:
            checks.append(
                check_bh_fdr(
                    [float(p) for p in p_values],
                    n_significant_threshold=int(opts.get("o7_min_significant", 1)),
                    q=float(opts.get("o7_q", 0.05)),
                )
            )

    return AuditReport(run_id=ctx.run_id, lane_id=ctx.lane_id, checks=checks)


def apply_gate(report: AuditReport, defaults: dict | None = None) -> AuditReport:
    defaults = defaults or load_validate_defaults()
    fail_on = set(defaults.get("fail_on", []))
    for check in report.checks:
        if check.id in fail_on and check.status == "WARN":
            check.status = "FAIL"
            check.detail += " (promoted to FAIL by gate_mode)"
    return report


def write_audit_outputs(
    report: AuditReport,
    paths: StoragePaths | None = None,
    *,
    regime_ic: dict | None = None,
) -> Path:
    paths = paths or StoragePaths.from_env()
    out_dir = paths.audit_root / "lanes" / report.lane_id / "runs" / report.run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / "summary.html"
    html_path.write_text(render_summary_html(report, regime_ic=regime_ic), encoding="utf-8")
    (out_dir / "summary.json").write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return html_path


def update_pending_validation(lane_id: str, run_id: str, status: str) -> None:
    path = resolve_local_path("research", "lanes", lane_id, "pending_validation.json")
    if not path.exists():
        return
    payload = json.loads(path.read_text(encoding="utf-8"))
    for row in payload.get("runs", []):
        if row.get("run_id") == run_id:
            row["status"] = status
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def update_run_manifest_validation(ctx: RunContext, status: str) -> None:
    manifest_path = ctx.run_dir / "manifest.json"
    manifest = dict(ctx.manifest)
    manifest["validation_status"] = status
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def audit_run(
    lane_id: str,
    run_id: str,
    *,
    price_data: pd.DataFrame | None = None,
    audit_options: dict | None = None,
) -> AuditReport:
    setup_service_logging("validate", lane_id=lane_id)
    loader = RunLoader(lane_id)
    ctx = loader.load(run_id)
    lane_config = load_lane_config(lane_id)
    report = apply_gate(run_checks(ctx, price_data=price_data, lane_config=lane_config, audit_options=audit_options))
    best_combo = ctx.best_combo_id()
    regime_ic = ctx.load_regime_ic(best_combo) if best_combo else None
    if regime_ic and (summary := _regime_ic_high_low(regime_ic.get("by_regime") or {})):
        report._regime_ic_summary = summary  # type: ignore[attr-defined]
    write_audit_outputs(report, regime_ic=regime_ic)
    final_status = "validated" if report.overall == "PASS" else "failed"
    update_pending_validation(lane_id, run_id, final_status)
    update_run_manifest_validation(ctx, final_status)
    logger.info(f"audit {lane_id}/{run_id}: {report.overall}")
    return report


def audit_pending(lane_id: str) -> list[AuditReport]:
    loader = RunLoader(lane_id)
    reports: list[AuditReport] = []
    for run_id in loader.list_pending_run_ids():
        reports.append(audit_run(lane_id, run_id))
    return reports
