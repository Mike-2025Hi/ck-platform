"""Regime-conditioned IC analysis — labels daily IC by market environment."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from ck_contracts.config_loader import load_yaml
from loguru import logger

from ck_research.analyze.ic import (
    _load_combo_row,
    _load_detail_trades,
    _resolve_price_panel,
    daily_spearman_ic,
    forward_returns,
    summarize_ic,
)
from ck_research.lane import LaneContext, project_root
from ck_research.metrics import equity_curve_from_trades, summarize_metrics
from ck_research.regime import ma20_breadth_on_date
from ck_research.regime_config import (
    RegimeSetSpec,
    lane_regime_analysis_enabled,
    resolve_regime_set,
)
from ck_research.rolling_universe import lookup_universe_at
from ck_research.runner import _load_price_data, _resolve_symbols
from ck_research.scoring import composite_signal
from ck_research.store import ResultStore
from ck_research.worker import BacktestWorker

TRADING_DAYS = 252


def label_daily_ic_by_regime(
    daily_ic: pd.Series,
    breadth_labels: pd.Series,
    regime_spec: RegimeSetSpec,
) -> dict[str, pd.Series]:
    """Bucket daily IC by regime label; exclude days without breadth."""
    high = regime_spec.labels["high"]
    low = regime_spec.labels["low"]
    buckets: dict[str, list[tuple[pd.Timestamp, float]]] = {high: [], low: []}

    for dt, ic_val in daily_ic.items():
        ts = pd.Timestamp(dt)
        if ts not in breadth_labels.index:
            continue
        label = breadth_labels[ts]
        if label not in buckets:
            continue
        buckets[label].append((ts, float(ic_val)))

    return {
        label: pd.Series(dict(items)).sort_index() if items else pd.Series(dtype=float)
        for label, items in buckets.items()
    }


def summarize_regime_ic(labeled: dict[str, pd.Series]) -> dict[str, dict[str, float | int]]:
    """Summarize each regime bucket with IC stats."""
    return {label: summarize_ic(series) for label, series in labeled.items()}


def compute_breadth_labels(
    panel: pd.DataFrame,
    ic_dates: pd.DatetimeIndex,
    regime_spec: RegimeSetSpec,
    *,
    universe_by_date: dict[pd.Timestamp, set[str]] | None = None,
) -> pd.Series:
    """Map each IC date to regime label; omit dates with insufficient breadth."""
    labels: dict[pd.Timestamp, str] = {}
    high_label = regime_spec.labels["high"]
    low_label = regime_spec.labels["low"]

    for dt in ic_dates:
        ts = pd.Timestamp(dt)
        universe: set[str] | None = None
        if universe_by_date is not None:
            universe = lookup_universe_at(universe_by_date, ts)
        breadth = ma20_breadth_on_date(
            panel,
            ts,
            universe_symbols=universe,
            min_symbols=regime_spec.min_symbols,
        )
        if breadth is None:
            continue
        labels[ts] = high_label if breadth >= regime_spec.threshold else low_label

    return pd.Series(labels).sort_index()


def compute_rolling_ic_windows(
    daily_ic: pd.Series,
    *,
    window_days: int = 252,
    step_days: int = 21,
) -> dict[str, Any]:
    """Rolling IC stability windows for O2 validation."""
    if daily_ic.empty:
        return {
            "window_days": window_days,
            "step_days": step_days,
            "summary": {
                "median_positive_ic_ratio": 0.0,
                "min_positive_ic_ratio": 0.0,
                "pct_windows_ic_mean_positive": 0.0,
            },
            "windows": [],
        }

    sorted_ic = daily_ic.sort_index()
    windows: list[dict[str, Any]] = []
    n = len(sorted_ic)
    for end_idx in range(window_days - 1, n, step_days):
        start_idx = end_idx - window_days + 1
        if start_idx < 0:
            continue
        window = sorted_ic.iloc[start_idx : end_idx + 1]
        if len(window) < window_days:
            continue
        summary = summarize_ic(window)
        windows.append({
            "end_date": window.index[-1].strftime("%Y-%m-%d"),
            "ic_mean": round(float(summary["ic_mean"]), 6),
            "positive_ic_ratio": round(float(summary["positive_ic_ratio"]), 6),
            "n_days": int(summary["n_days"]),
        })

    if not windows:
        return {
            "window_days": window_days,
            "step_days": step_days,
            "summary": {
                "median_positive_ic_ratio": 0.0,
                "min_positive_ic_ratio": 0.0,
                "pct_windows_ic_mean_positive": 0.0,
            },
            "windows": [],
        }

    ratios = [w["positive_ic_ratio"] for w in windows]
    ic_means = [w["ic_mean"] for w in windows]
    return {
        "window_days": window_days,
        "step_days": step_days,
        "summary": {
            "median_positive_ic_ratio": round(float(np.median(ratios)), 6),
            "min_positive_ic_ratio": round(float(min(ratios)), 6),
            "pct_windows_ic_mean_positive": round(
                float(sum(1 for m in ic_means if m > 0) / len(ic_means)), 6
            ),
        },
        "windows": windows,
    }


def compute_yearly_sharpe_from_trades(
    trades: list[dict[str, Any]],
    *,
    initial_capital: float = 1_000_000.0,
    price_panel: pd.DataFrame | None = None,
) -> dict[str, dict[str, float | int]]:
    """Aggregate yearly Sharpe from combo trades; empty when no trades."""
    if not trades:
        return {}

    if price_panel is None:
        rows = [
            {"date": t["date"], "symbol": str(t["symbol"]), "close": float(t["price"])}
            for t in trades
        ]
        price_panel = pd.DataFrame(rows).drop_duplicates(["date", "symbol"], keep="last")

    equity = equity_curve_from_trades(trades, initial_capital, price_panel)
    if equity.empty:
        return {}

    yearly: dict[str, dict[str, float | int]] = {}
    for year, group in equity.groupby(equity.index.year):
        metrics = summarize_metrics(group)
        yearly[str(year)] = {
            "sharpe": round(metrics["sharpe"], 6),
            "ann_return": round(metrics["ann_return"], 6),
            "n_days": len(group),
        }
    return yearly


def analyze_regime_ic_from_panel(
    price_panel: pd.DataFrame,
    factor_values: pd.DataFrame,
    *,
    scoring_mode: str = "raw",
    regime_spec: RegimeSetSpec,
    universe_by_date: dict[pd.Timestamp, set[str]] | None = None,
    trades: list[dict[str, Any]] | None = None,
    initial_capital: float = 1_000_000.0,
) -> dict[str, Any]:
    """Compute regime-conditioned IC report from price panel and factors."""
    signals = composite_signal(factor_values, mode=scoring_mode)
    fwd = forward_returns(price_panel)
    daily_ic = daily_spearman_ic(signals, fwd)

    breadth_labels = compute_breadth_labels(
        price_panel,
        pd.DatetimeIndex(daily_ic.index),
        regime_spec,
        universe_by_date=universe_by_date,
    )
    labeled = label_daily_ic_by_regime(daily_ic, breadth_labels, regime_spec)
    by_regime = summarize_regime_ic(labeled)

    included_dates = set(breadth_labels.index)
    overall_ic = daily_ic[daily_ic.index.isin(included_dates)]
    overall = summarize_ic(overall_ic)

    rolling = compute_rolling_ic_windows(daily_ic)
    yearly = compute_yearly_sharpe_from_trades(
        trades or [],
        initial_capital=initial_capital,
        price_panel=price_panel,
    )

    return {
        "regime_set": regime_spec.name,
        "regime_set_version": regime_spec.version,
        "overall": overall,
        "by_regime": by_regime,
        "rolling": rolling,
        "yearly": yearly,
    }


def analyze_regime_ic(
    lane_id: str,
    run_id: str,
    combo_id: str,
    *,
    regime_set: str | None = None,
    config_root: Path | None = None,
) -> int:
    """Compute regime IC for a combo and write analysis/regime_ic_{combo_id}.json."""
    if lane_id != "trend":
        logger.error(f"regime-ic only supported for trend lane, got {lane_id!r}")
        return 2

    root = config_root or project_root()
    if not lane_regime_analysis_enabled(lane_id, config_root=root):
        logger.error(f"regime_analysis not enabled for lane {lane_id}")
        return 3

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

    if not combo["factors"]:
        logger.error(f"combo {combo_id} has no factors")
        return 4

    try:
        spec = resolve_regime_set(lane_id, config_root=root, override=regime_set)
    except (ValueError, FileNotFoundError) as exc:
        logger.error(str(exc))
        return 5

    price_panel = _resolve_price_panel(lane, manifest, combo, run_dir, config_root=root)
    if price_panel.empty:
        logger.error("empty price panel for regime IC analysis")
        return 6

    universe_by_date: dict[pd.Timestamp, set[str]] | None = None
    try:
        grid_cfg = load_yaml(lane.lane_config_path.parent / "grid.yaml")
        symbols = _resolve_symbols(lane, grid_cfg)
        window_start = str(manifest.get("window_start"))
        window_end = str(manifest.get("window_end"))
        _, universe_by_date = _load_price_data(lane, window_start, window_end, symbols)
    except Exception as exc:
        logger.debug(f"rolling universe unavailable for regime IC: {exc}")

    worker = BacktestWorker.from_defaults(config_root=root)
    factor_values = worker.compute_factors(
        combo["factors"],
        price_panel,
        lane_id=lane_id,
        use_cache=False,
    )
    if factor_values.empty:
        logger.error(f"no factor values for combo {combo_id}")
        return 7

    trades = _load_detail_trades(run_dir, combo_id)
    initial_capital = float(manifest.get("initial_capital", 1_000_000.0))

    report = analyze_regime_ic_from_panel(
        price_panel,
        factor_values,
        scoring_mode=combo.get("scoring_mode", "raw"),
        regime_spec=spec,
        universe_by_date=universe_by_date,
        trades=trades,
        initial_capital=initial_capital,
    )
    report.update({
        "combo_id": combo_id,
        "lane_id": lane_id,
        "run_id": run_id,
        "factors": combo["factors"],
        "scoring_mode": combo.get("scoring_mode", "raw"),
    })

    out_dir = run_dir / "analysis"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"regime_ic_{combo_id}.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info(f"regime IC analysis written: {out_path}")
    return 0
