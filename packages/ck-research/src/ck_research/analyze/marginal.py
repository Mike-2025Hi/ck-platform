"""Leave-one-out marginal contribution — delta Sharpe per factor."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
from ck_contracts.config_loader import load_yaml
from loguru import logger

from ck_research.analyze.ic import _load_combo_row, _load_detail_trades, _price_panel_from_trades
from ck_research.lane import LaneContext, project_root
from ck_research.runner import _load_price_data, _resolve_symbols
from ck_research.store import ResultStore
from ck_research.worker import BacktestWorker


def compute_marginal(
    worker: BacktestWorker,
    combo: dict[str, Any],
    window_start: str,
    window_end: str,
    price_data: pd.DataFrame,
    *,
    universe_by_date: dict[pd.Timestamp, set[str]] | None = None,
) -> dict[str, Any]:
    """Leave-one-out Sharpe deltas for each factor in *combo*."""
    baseline = worker.evaluate(
        combo,
        window_start,
        window_end,
        price_data,
        universe_by_date=universe_by_date,
    )
    baseline_sharpe = float(baseline.metrics.get("sharpe", 0.0))
    factors = list(combo.get("factors") or [])
    contributions: list[dict[str, Any]] = []

    for factor in factors:
        remaining = [f for f in factors if f != factor]
        if not remaining:
            continue
        reduced = {**combo, "factors": remaining}
        result = worker.evaluate(
            reduced,
            window_start,
            window_end,
            price_data,
            universe_by_date=universe_by_date,
        )
        without_sharpe = float(result.metrics.get("sharpe", 0.0))
        contributions.append({
            "factor": factor,
            "sharpe_without": round(without_sharpe, 6),
            "delta_sharpe": round(baseline_sharpe - without_sharpe, 6),
        })

    return {
        "combo_id": combo.get("combo_id"),
        "baseline_sharpe": round(baseline_sharpe, 6),
        "contributions": contributions,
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
        logger.debug("warehouse unavailable for marginal; falling back to trade prices")

    trades = _load_detail_trades(run_dir, combo["combo_id"])
    return _price_panel_from_trades(trades), None


def analyze_marginal(
    lane_id: str,
    run_id: str,
    combo_id: str,
    *,
    config_root: Path | None = None,
) -> int:
    """Compute leave-one-out marginal contribution and write analysis JSON."""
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
        logger.error(f"combo {combo_id} needs at least 2 factors for marginal analysis")
        return 3

    price_panel, universe_by_date = _resolve_price_panel(lane, manifest, combo, run_dir)
    if price_panel.empty:
        logger.error("empty price panel for marginal analysis")
        return 4

    worker = BacktestWorker.from_defaults(config_root=root)
    grid_cfg = load_yaml(lane.lane_config_path.parent / "grid.yaml")
    worker.top_k = int(grid_cfg.get("top_k", worker.top_k))

    report = compute_marginal(
        worker,
        combo,
        str(manifest.get("window_start")),
        str(manifest.get("window_end")),
        price_panel,
        universe_by_date=universe_by_date,
    )
    report.update({
        "lane_id": lane_id,
        "run_id": run_id,
        "factors": factors,
    })

    out_dir = run_dir / "analysis"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"marginal_{combo_id}.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info(f"marginal analysis written: {out_path}")
    return 0
