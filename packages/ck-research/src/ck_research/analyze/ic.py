"""Lightweight IC analyzer — daily Spearman IC vs 1-day forward return."""
from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from ck_contracts.config_loader import load_yaml
from loguru import logger

from ck_research.lane import LaneContext, project_root
from ck_research.runner import _load_price_data, _resolve_symbols
from ck_research.scoring import composite_signal
from ck_research.store import ResultStore
from ck_research.worker import BacktestWorker


def forward_returns(price_panel: pd.DataFrame) -> pd.Series:
    """1-day forward return indexed by (date, symbol)."""
    panel = price_panel.sort_values(["symbol", "date"]).copy()
    panel["date"] = pd.to_datetime(panel["date"])
    panel["fwd_ret"] = panel.groupby("symbol")["close"].pct_change().shift(-1)
    return panel.set_index(["date", "symbol"])["fwd_ret"]


def _spearman_corr(x: pd.Series, y: pd.Series) -> float:
    """Spearman correlation via Pearson on ranks (no scipy)."""
    if len(x) < 2:
        return float("nan")
    return x.rank(method="average").corr(y.rank(method="average"))


def daily_spearman_ic(signals: pd.Series, forward_rets: pd.Series) -> pd.Series:
    """Cross-sectional Spearman IC per date."""
    aligned = pd.concat(
        [signals.rename("signal"), forward_rets.rename("fwd")],
        axis=1,
    ).dropna()
    if aligned.empty:
        return pd.Series(dtype=float)

    daily: dict[pd.Timestamp, float] = {}
    for dt, group in aligned.groupby(level=0):
        if len(group) < 3:
            continue
        ic = _spearman_corr(group["signal"], group["fwd"])
        if ic is not None and not np.isnan(ic):
            daily[pd.Timestamp(dt)] = float(ic)
    return pd.Series(daily).sort_index()


def positive_ic_ratio(daily_ic: pd.Series) -> float:
    """Fraction of days with daily_ic > 0."""
    if daily_ic.empty:
        return 0.0
    return float((daily_ic > 0).sum() / len(daily_ic))


def summarize_ic(daily_ic: pd.Series) -> dict[str, float | int]:
    if daily_ic.empty:
        return {
            "ic_mean": 0.0,
            "ic_std": 0.0,
            "ic_ir": 0.0,
            "positive_ic_ratio": 0.0,
            "n_days": 0,
        }
    mean = float(daily_ic.mean())
    std = float(daily_ic.std(ddof=1)) if len(daily_ic) > 1 else 0.0
    ir = mean / std if std > 0 else 0.0
    return {
        "ic_mean": mean,
        "ic_std": std,
        "ic_ir": ir,
        "positive_ic_ratio": positive_ic_ratio(daily_ic),
        "n_days": len(daily_ic),
    }


def quintile_spread(signals: pd.Series, forward_rets: pd.Series) -> float:
    """Mean daily spread: top-quintile minus bottom-quintile forward return."""
    aligned = pd.concat(
        [signals.rename("signal"), forward_rets.rename("fwd")],
        axis=1,
    ).dropna()
    if aligned.empty:
        return 0.0

    spreads: list[float] = []
    for _, group in aligned.groupby(level=0):
        if len(group) < 5:
            continue
        ranked = group.copy()
        ranked["quintile"] = pd.qcut(
            ranked["signal"].rank(method="first"),
            5,
            labels=False,
            duplicates="drop",
        )
        top = ranked.loc[ranked["quintile"] == 4, "fwd"].mean()
        bottom = ranked.loc[ranked["quintile"] == 0, "fwd"].mean()
        if pd.notna(top) and pd.notna(bottom):
            spreads.append(float(top - bottom))
    return float(np.mean(spreads)) if spreads else 0.0


def analyze_ic_from_panel(
    price_panel: pd.DataFrame,
    factor_values: pd.DataFrame,
    *,
    scoring_mode: str = "raw",
) -> dict[str, Any]:
    """Compute IC summary from price panel and factor matrix."""
    signals = composite_signal(factor_values, mode=scoring_mode)
    fwd = forward_returns(price_panel)
    daily_ic = daily_spearman_ic(signals, fwd)
    summary = summarize_ic(daily_ic)
    summary["quintile_spread"] = quintile_spread(signals, fwd)
    summary["daily_ic"] = [
        {"date": dt.strftime("%Y-%m-%d"), "ic": round(float(val), 6)}
        for dt, val in daily_ic.items()
    ]
    return summary


def _load_combo_row(run_dir: Path, combo_id: str) -> dict[str, Any]:
    results_path = run_dir / "results.parquet"
    if not results_path.exists():
        raise FileNotFoundError(f"results.parquet missing for run {run_dir.name}")
    df = pd.read_parquet(results_path)
    match = df[df["combo_id"].astype(str) == combo_id]
    if match.empty:
        raise FileNotFoundError(f"combo not found: {combo_id}")
    row = match.iloc[0]
    factors = row.get("factors")
    if factors is None or (isinstance(factors, float) and np.isnan(factors)):
        factors = []
    elif not isinstance(factors, list):
        factors = list(factors)
    return {
        "combo_id": combo_id,
        "strategy_id": row.get("strategy_id", "trend"),
        "factors": factors,
        "scoring_mode": row.get("scoring_mode", "raw"),
    }


def _load_detail_trades(run_dir: Path, combo_id: str) -> list[dict[str, Any]]:
    path = run_dir / "details" / f"{combo_id}.json.gz"
    if not path.exists():
        return []
    with gzip.open(path, "rt", encoding="utf-8") as f:
        detail = json.load(f)
    return detail.get("trades") or []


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


def _resolve_price_panel(
    lane: LaneContext,
    manifest: dict[str, Any],
    combo: dict[str, Any],
    run_dir: Path,
    *,
    config_root: Path,
) -> pd.DataFrame:
    window_start = str(manifest.get("window_start"))
    window_end = str(manifest.get("window_end"))
    grid_cfg = load_yaml(lane.lane_config_path.parent / "grid.yaml")
    symbols = _resolve_symbols(lane, grid_cfg)
    if not symbols:
        trades = _load_detail_trades(run_dir, combo["combo_id"])
        symbols = sorted({str(t["symbol"]) for t in trades})

    try:
        price_data, _ = _load_price_data(lane, window_start, window_end, symbols)
        if not price_data.empty:
            return price_data
    except FileNotFoundError:
        logger.debug("warehouse unavailable for IC; falling back to trade prices")

    trades = _load_detail_trades(run_dir, combo["combo_id"])
    return _price_panel_from_trades(trades)


def analyze_ic(
    lane_id: str,
    run_id: str,
    combo_id: str,
    *,
    config_root: Path | None = None,
) -> int:
    """Compute IC for a combo and write ``analysis/ic_{combo_id}.json``."""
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

    if not combo["factors"]:
        logger.error(f"combo {combo_id} has no factors")
        return 3

    price_panel = _resolve_price_panel(lane, manifest, combo, run_dir, config_root=root)
    if price_panel.empty:
        logger.error("empty price panel for IC analysis")
        return 4

    worker = BacktestWorker.from_defaults(config_root=root)
    factor_values = worker.compute_factors(
        combo["factors"],
        price_panel,
        lane_id=lane_id,
        use_cache=False,
    )
    if factor_values.empty:
        logger.error(f"no factor values for combo {combo_id}")
        return 5

    report = analyze_ic_from_panel(
        price_panel,
        factor_values,
        scoring_mode=combo.get("scoring_mode", "raw"),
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
    out_path = out_dir / f"ic_{combo_id}.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info(f"IC analysis written: {out_path}")
    return 0
