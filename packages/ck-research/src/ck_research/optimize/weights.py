"""Simplex grid weight optimizer — maximize IS Sharpe, report OOS for display."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
from ck_contracts.config_loader import load_yaml
from loguru import logger

from ck_research.analyze.ic import _load_combo_row, _load_detail_trades, _price_panel_from_trades
from ck_research.enrich import resolve_selection_window
from ck_research.lane import LaneContext, project_root
from ck_research.rebalance import resolve_execution_config
from ck_research.runner import _load_price_data, _resolve_symbols
from ck_research.scoring import weighted_composite
from ck_research.store import ResultStore
from ck_research.worker import BacktestWorker

DISCLAIMER = "OOS Sharpe is reported for display only; not used in search."


def equal_weight_vector(n_factors: int) -> list[float]:
    if n_factors <= 0:
        return []
    w = 1.0 / n_factors
    return [w] * n_factors


def simplex_grid(n_factors: int, *, step: float = 0.1) -> list[list[float]]:
    """Lattice on the probability simplex: weights sum to 1, each w >= 0."""
    if n_factors <= 0:
        return []
    if n_factors == 1:
        return [[1.0]]

    n_steps = round(1.0 / step)
    results: list[list[float]] = []

    def recurse(remaining: int, budget_steps: int, prefix: list[float]) -> None:
        if remaining == 1:
            w = budget_steps * step
            if w >= -1e-9:
                results.append(prefix + [round(w, 10)])
            return
        for i in range(budget_steps + 1):
            recurse(remaining - 1, budget_steps - i, prefix + [round(i * step, 10)])

    recurse(n_factors, n_steps, [])
    return results


def _weights_dict(factors: list[str], weights: list[float]) -> dict[str, float]:
    return {factor: float(weight) for factor, weight in zip(factors, weights, strict=True)}


def _metric_snapshot(metrics: dict[str, Any]) -> dict[str, float]:
    return {
        "is_sharpe": round(float(metrics.get("sharpe", 0.0)), 6),
        "is_ann_return": round(float(metrics.get("ann_return", 0.0)), 6),
        "is_max_dd": round(float(metrics.get("max_dd", 0.0)), 6),
    }


def optimize_weights(
    worker: BacktestWorker,
    combo: dict[str, Any],
    *,
    is_start: str,
    is_end: str,
    oos_start: str | None,
    oos_end: str | None,
    price_data: pd.DataFrame,
    step: float = 0.1,
    universe_by_date: dict[pd.Timestamp, set[str]] | None = None,
) -> dict[str, Any]:
    """Grid-search simplex weights maximizing IS Sharpe; OOS metrics for display."""
    factors = list(combo.get("factors") or [])
    if len(factors) < 2:
        raise ValueError("weight optimization requires at least 2 factors")

    equal_w = equal_weight_vector(len(factors))
    equal_combo = {**combo, "factor_weights": _weights_dict(factors, equal_w)}
    equal_is = worker.evaluate(
        equal_combo,
        is_start,
        is_end,
        price_data,
        universe_by_date=universe_by_date,
    )
    equal_oos_metrics: dict[str, float] = {}
    if oos_start and oos_end:
        equal_oos = worker.evaluate(
            equal_combo,
            oos_start,
            oos_end,
            price_data,
            universe_by_date=universe_by_date,
        )
        equal_oos_metrics = {
            "oos_sharpe": round(float(equal_oos.metrics.get("sharpe", 0.0)), 6),
            "oos_ann_return": round(float(equal_oos.metrics.get("ann_return", 0.0)), 6),
            "oos_max_dd": round(float(equal_oos.metrics.get("max_dd", 0.0)), 6),
        }

    best_weights = list(equal_w)
    best_is_sharpe = float(equal_is.metrics.get("sharpe", 0.0))
    best_is_metrics = _metric_snapshot(equal_is.metrics)

    for candidate in simplex_grid(len(factors), step=step):
        trial_combo = {**combo, "factor_weights": _weights_dict(factors, candidate)}
        result = worker.evaluate(
            trial_combo,
            is_start,
            is_end,
            price_data,
            universe_by_date=universe_by_date,
        )
        sharpe = float(result.metrics.get("sharpe", 0.0))
        if sharpe > best_is_sharpe + 1e-12:
            best_is_sharpe = sharpe
            best_weights = list(candidate)
            best_is_metrics = _metric_snapshot(result.metrics)

    optimized_combo = {**combo, "factor_weights": _weights_dict(factors, best_weights)}
    optimized_oos_metrics: dict[str, float] = {}
    if oos_start and oos_end:
        opt_oos = worker.evaluate(
            optimized_combo,
            oos_start,
            oos_end,
            price_data,
            universe_by_date=universe_by_date,
        )
        optimized_oos_metrics = {
            "oos_sharpe": round(float(opt_oos.metrics.get("sharpe", 0.0)), 6),
            "oos_ann_return": round(float(opt_oos.metrics.get("ann_return", 0.0)), 6),
            "oos_max_dd": round(float(opt_oos.metrics.get("max_dd", 0.0)), 6),
        }

    return {
        "combo_id": combo.get("combo_id"),
        "factors": factors,
        "scoring_mode": combo.get("scoring_mode", "raw"),
        "grid_step": step,
        "disclaimer": DISCLAIMER,
        "equal_weight": {
            "weights": [round(w, 6) for w in equal_w],
            **_metric_snapshot(equal_is.metrics),
            **equal_oos_metrics,
        },
        "optimized": {
            "weights": [round(w, 6) for w in best_weights],
            **best_is_metrics,
            **optimized_oos_metrics,
        },
    }


def _resolve_price_panel(
    lane: LaneContext,
    manifest: dict[str, Any],
    combo: dict[str, Any],
    run_dir: Path,
) -> tuple[pd.DataFrame, dict[pd.Timestamp, set[str]] | None]:
    window_start = str(manifest.get("window_start"))
    window_end = str(manifest.get("window_end"))
    grid_cfg = load_yaml(lane.lane_config_path.parent / "grid.yaml")
    symbols = _resolve_symbols(lane, grid_cfg)
    if not symbols:
        trades = _load_detail_trades(run_dir, combo["combo_id"])
        symbols = sorted({str(t["symbol"]) for t in trades})

    try:
        price_data, universe_by_date = _load_price_data(lane, window_start, window_end, symbols)
        if not price_data.empty:
            return price_data, universe_by_date
    except FileNotFoundError:
        logger.debug("warehouse unavailable for weight optimize; falling back to trade prices")

    trades = _load_detail_trades(run_dir, combo["combo_id"])
    return _price_panel_from_trades(trades), None


def analyze_optimize_weights(
    lane_id: str,
    run_id: str,
    combo_id: str,
    *,
    config_root: Path | None = None,
    step: float = 0.1,
) -> int:
    """Run weight grid search and write ``analysis/weights_{combo_id}.json``."""
    root = config_root or project_root()
    lane = LaneContext.from_config(lane_id, config_root=root)
    store = ResultStore(lane)
    try:
        manifest = store.load_run_manifest(run_id)
    except FileNotFoundError:
        logger.error(f"run not found: {lane_id}/{run_id}")
        return 1

    run_dir = lane.runs_root / run_id
    try:
        combo = _load_combo_row(run_dir, combo_id)
    except FileNotFoundError as exc:
        logger.error(str(exc))
        return 2

    factors = combo.get("factors") or []
    if len(factors) < 2:
        logger.error(f"combo {combo_id} needs at least 2 factors for weight optimization")
        return 3

    selection = resolve_selection_window(lane, manifest, config_root=root)
    is_start = selection.get("train_start")
    is_end = selection.get("train_end")
    if not is_start or not is_end:
        logger.error("IS selection window missing from manifest or lane yaml")
        return 4

    price_panel, universe_by_date = _resolve_price_panel(lane, manifest, combo, run_dir)
    if price_panel.empty:
        logger.error("empty price panel for weight optimization")
        return 5

    worker = BacktestWorker.from_defaults(config_root=root)
    grid_cfg = load_yaml(lane.lane_config_path.parent / "grid.yaml")
    defaults = load_yaml(root / "config" / "research" / "defaults.yaml")
    worker = BacktestWorker(
        initial_capital=worker.initial_capital,
        commission_rate=worker.commission_rate,
        slippage_rate=worker.slippage_rate,
        top_k=int(grid_cfg.get("top_k", worker.top_k)),
        workers=worker.workers,
        lane_config=lane.config,
        grid_config=grid_cfg,
        execution=resolve_execution_config(
            {},
            grid_cfg=grid_cfg,
            lane_cfg=lane.config,
            defaults=defaults.get("execution", {}),
        ),
    )

    report = optimize_weights(
        worker,
        combo,
        is_start=str(is_start),
        is_end=str(is_end),
        oos_start=str(selection["oos_start"]) if selection.get("oos_start") else None,
        oos_end=str(selection["oos_end"]) if selection.get("oos_end") else None,
        price_data=price_panel,
        step=step,
        universe_by_date=universe_by_date,
    )
    report.update({
        "lane_id": lane_id,
        "run_id": run_id,
        "is_window": {"start": str(is_start), "end": str(is_end)},
        "oos_window": {
            "start": selection.get("oos_start"),
            "end": selection.get("oos_end"),
        },
    })

    out_dir = run_dir / "analysis"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"weights_{combo_id}.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info(f"weight optimization written: {out_path}")
    return 0


__all__ = [
    "DISCLAIMER",
    "analyze_optimize_weights",
    "equal_weight_vector",
    "optimize_weights",
    "simplex_grid",
    "weighted_composite",
]
