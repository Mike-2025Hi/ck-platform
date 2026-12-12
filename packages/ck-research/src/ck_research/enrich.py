"""Enrich existing run results with portfolio metrics and IS/OOS windows."""
from __future__ import annotations

import gzip
import json
import os
from pathlib import Path
from typing import Any

import pandas as pd
from ck_contracts.config_loader import load_yaml
from loguru import logger

from ck_research.lane import LaneContext, project_root
from ck_research.metrics import equity_curve_from_trades, summarize_metrics
from ck_research.rebalance import resolve_execution_config
from ck_research.runner import _load_price_data, _resolve_symbols, evaluate_combos
from ck_research.store import ResultStore
from ck_research.worker import BacktestWorker

METRIC_COLUMNS = (
    "sharpe",
    "ann_return",
    "max_dd",
    "is_sharpe",
    "is_ann_return",
    "is_max_dd",
    "oos_sharpe",
    "oos_ann_return",
    "oos_max_dd",
)


def resolve_selection_window(
    lane: LaneContext,
    manifest: dict[str, Any],
    *,
    config_root: Path | None = None,
) -> dict[str, str | None]:
    """Resolve IS/OOS bounds from manifest or lane grid yaml."""
    if selection := manifest.get("selection_window"):
        return _normalize_selection_window(
            selection,
            {
                "start": manifest.get("window_start"),
                "end": manifest.get("window_end"),
            },
        )

    for key in ("is_start", "is_end", "oos_start", "oos_end"):
        if manifest.get(key):
            return {
                "train_start": manifest.get("is_start") or manifest.get("window_start"),
                "train_end": manifest.get("is_end") or manifest.get("window_end"),
                "oos_start": manifest.get("oos_start"),
                "oos_end": manifest.get("oos_end") or manifest.get("window_end"),
            }

    root = config_root or project_root()
    lane_dir = root / "config" / "research" / "lanes" / lane.lane_id
    for grid_name in ("e2e_final.yaml", "grid.yaml"):
        grid_path = lane_dir / grid_name
        if not grid_path.exists():
            continue
        grid_cfg = load_yaml(grid_path)
        if selection := grid_cfg.get("selection_window"):
            return _normalize_selection_window(selection, grid_cfg.get("window", {}))

    return {
        "train_start": manifest.get("window_start"),
        "train_end": manifest.get("window_end"),
        "oos_start": None,
        "oos_end": None,
    }


def _normalize_selection_window(
    selection: dict[str, Any],
    window: dict[str, Any] | None = None,
) -> dict[str, str | None]:
    window = window or {}
    return {
        "train_start": _as_date_str(selection.get("train_start") or window.get("start")),
        "train_end": _as_date_str(selection.get("train_end") or window.get("end")),
        "oos_start": _as_date_str(selection.get("oos_start")),
        "oos_end": _as_date_str(selection.get("oos_end") or window.get("end")),
    }


def _as_date_str(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def _load_detail(details_dir: Path, combo_id: str) -> dict[str, Any]:
    path = details_dir / f"{combo_id}.json.gz"
    if not path.exists():
        raise FileNotFoundError(f"detail missing for combo {combo_id}: {path}")
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def _price_panel_from_trades(trades: list[dict[str, Any]]) -> pd.DataFrame:
    rows = [
        {
            "date": trade["date"],
            "symbol": str(trade["symbol"]),
            "close": float(trade["price"]),
        }
        for trade in trades
    ]
    if not rows:
        return pd.DataFrame(columns=["date", "symbol", "close"])
    return pd.DataFrame(rows).drop_duplicates(["date", "symbol"], keep="last")


def _load_price_panel(
    lane: LaneContext,
    manifest: dict[str, Any],
    trades: list[dict[str, Any]],
) -> pd.DataFrame:
    symbols = sorted({str(trade["symbol"]) for trade in trades})
    window_start = manifest.get("window_start")
    window_end = manifest.get("window_end")
    if symbols and window_start and window_end:
        try:
            price_data, _ = _load_price_data(lane, str(window_start), str(window_end), symbols)
            if price_data is not None and not price_data.empty:
                return price_data[["date", "symbol", "close"]].copy()
        except FileNotFoundError:
            logger.debug("warehouse unavailable for enrich; falling back to trade prices")

    return _price_panel_from_trades(trades)


def _slice_equity(
    equity: pd.Series,
    start: str | None,
    end: str | None,
) -> pd.Series:
    if not start or not end or equity.empty:
        return pd.Series(dtype=float)
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    mask = (equity.index >= start_ts) & (equity.index <= end_ts)
    return equity.loc[mask]


def _compute_combo_metrics(
    trades: list[dict[str, Any]],
    price_panel: pd.DataFrame,
    initial_capital: float,
    selection: dict[str, str | None],
) -> dict[str, float]:
    equity = equity_curve_from_trades(trades, initial_capital, price_panel)
    full = summarize_metrics(equity)
    is_metrics = summarize_metrics(
        _slice_equity(equity, selection["train_start"], selection["train_end"])
    )
    oos_metrics = summarize_metrics(
        _slice_equity(equity, selection["oos_start"], selection["oos_end"])
    )
    return {
        "sharpe": full["sharpe"],
        "ann_return": full["ann_return"],
        "max_dd": full["max_dd"],
        "is_sharpe": is_metrics["sharpe"],
        "is_ann_return": is_metrics["ann_return"],
        "is_max_dd": is_metrics["max_dd"],
        "oos_sharpe": oos_metrics["sharpe"],
        "oos_ann_return": oos_metrics["ann_return"],
        "oos_max_dd": oos_metrics["max_dd"],
    }


def _run_was_train_only(manifest: dict[str, Any], selection: dict[str, str | None]) -> bool:
    window_end = selection.get("train_end") or manifest.get("window_end")
    oos_start = selection.get("oos_start")
    if not window_end or not oos_start:
        return False
    return pd.Timestamp(str(window_end)) < pd.Timestamp(str(oos_start))


def _load_grid_cfg(
    lane: LaneContext,
    manifest: dict[str, Any],
    *,
    config_root: Path,
) -> dict[str, Any]:
    mode = str(manifest.get("mode") or "")
    candidates = [f"{mode}.yaml", "e2e_final.yaml", "grid.yaml"] if mode else ["e2e_final.yaml", "grid.yaml"]
    lane_dir = config_root / "config" / "research" / "lanes" / lane.lane_id
    for name in candidates:
        path = lane_dir / name
        if path.exists():
            return load_yaml(path)
    return {}


def _build_enrich_worker(
    lane: LaneContext,
    grid_cfg: dict[str, Any],
    *,
    config_root: Path,
) -> BacktestWorker:
    worker = BacktestWorker.from_defaults(config_root=config_root)
    defaults = load_yaml(config_root / "config" / "research" / "defaults.yaml")
    worker.top_k = int(grid_cfg.get("top_k", worker.top_k))
    worker.execution = resolve_execution_config(
        {},
        grid_cfg=grid_cfg,
        lane_cfg=lane.config,
        defaults=defaults.get("execution", {}),
    )
    return worker


def _oos_metrics_from_eval(metrics: dict[str, Any] | None) -> dict[str, float]:
    metrics = metrics or {}
    return {
        "oos_sharpe": float(metrics.get("sharpe", 0.0)),
        "oos_ann_return": float(metrics.get("ann_return", 0.0)),
        "oos_max_dd": float(metrics.get("max_dd", 0.0)),
    }


def _evaluate_oos_metrics(
    lane: LaneContext,
    manifest: dict[str, Any],
    combos: list[dict[str, Any]],
    selection: dict[str, str | None],
    *,
    config_root: Path,
) -> dict[str, dict[str, float]]:
    oos_start = selection.get("oos_start")
    oos_end = selection.get("oos_end")
    if not oos_start or not oos_end or not combos:
        return {}

    grid_cfg = _load_grid_cfg(lane, manifest, config_root=config_root)
    symbols = _resolve_symbols(lane, grid_cfg)
    try:
        price_data, universe_by_date = _load_price_data(
            lane,
            str(oos_start),
            str(oos_end),
            symbols,
        )
    except FileNotFoundError as exc:
        logger.error(f"OOS price data unavailable for enrich: {exc}")
        return {}

    if price_data.empty:
        logger.error("empty OOS price data during enrich")
        return {}

    worker = _build_enrich_worker(lane, grid_cfg, config_root=config_root)
    logger.info(
        f"enrich OOS re-eval: {len(combos)} combos on {oos_start}→{oos_end}"
    )
    eval_results = evaluate_combos(
        worker,
        combos,
        str(oos_start),
        str(oos_end),
        price_data,
        universe_by_date=universe_by_date,
    )
    return {
        str(result.combo_id): _oos_metrics_from_eval(result.metrics)
        for result in eval_results
        if result.combo_id
    }


def enrich_run(
    lane_id: str,
    run_id: str,
    *,
    config_root: Path | None = None,
) -> int:
    """Patch results.parquet with full-period and IS/OOS metric columns."""
    root = config_root or project_root()
    lane = LaneContext.from_config(lane_id, config_root=root)
    store = ResultStore(lane)

    try:
        manifest = store.load_run_manifest(run_id)
    except FileNotFoundError:
        logger.error(f"Run {run_id} not found for lane {lane_id}")
        return 1

    run_dir = lane.runs_root / run_id
    results_path = run_dir / "results.parquet"
    if not results_path.exists():
        logger.error(f"results.parquet missing for run {run_id}")
        return 2

    df = pd.read_parquet(results_path)
    if df.empty:
        logger.warning(f"run {run_id} has empty results.parquet")
        return 0

    selection = resolve_selection_window(lane, manifest, config_root=root)
    worker = BacktestWorker.from_defaults(config_root=root)
    details_dir = run_dir / "details"

    all_trades: list[dict[str, Any]] = []
    for combo_id in df["combo_id"].astype(str):
        detail = _load_detail(details_dir, combo_id)
        all_trades.extend(detail.get("trades", []))
    price_panel = _load_price_panel(lane, manifest, all_trades)

    oos_metrics_by_combo: dict[str, dict[str, float]] = {}
    if _run_was_train_only(manifest, selection):
        combos = manifest.get("combos") or []
        if not combos:
            combos = [
                {
                    "combo_id": str(row["combo_id"]),
                    "strategy_id": row.get("strategy_id"),
                    "factors": row.get("factors"),
                    "scoring_mode": row.get("scoring_mode"),
                }
                for row in df.to_dict(orient="records")
            ]
        oos_metrics_by_combo = _evaluate_oos_metrics(
            lane,
            manifest,
            combos,
            selection,
            config_root=root,
        )

    enriched_rows: list[dict[str, Any]] = []
    for row in df.itertuples(index=False):
        row_dict = row._asdict()
        combo_id = str(row_dict["combo_id"])
        detail = _load_detail(details_dir, combo_id)
        metrics = _compute_combo_metrics(
            detail.get("trades", []),
            price_panel,
            worker.initial_capital,
            selection,
        )
        if combo_id in oos_metrics_by_combo:
            metrics.update(oos_metrics_by_combo[combo_id])
        row_dict.update(metrics)
        enriched_rows.append(row_dict)

    out_df = pd.DataFrame(enriched_rows)
    tmp_path = run_dir / "results.parquet.tmp"
    out_df.to_parquet(tmp_path, index=False)
    os.replace(tmp_path, results_path)

    logger.info(f"enriched run {run_id}: {len(out_df)} combos")
    return 0
