"""Factor matrix materialize — precompute lane factor pool (R-08)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from ck_contracts.logging import setup_service_logging
from ck_contracts.paths import StoragePaths
from ck_data.cleaner import DataCleaner
from ck_data.warehouse import WarehouseReader
from loguru import logger

from ck_research.factor_cache import cache_hit, write_materialized_cache
from ck_research.factors.base import list_factors_for_lane, load_lane_factors
from ck_research.lane import LaneContext, project_root
from ck_research.rolling_universe import (
    prepare_rolling_liquidity_backtest_cached,
    use_rolling_universe,
)
from ck_research.run_meta import warehouse_snapshot_id
from ck_research.universe import select_universe
from ck_research.worker import BacktestWorker


def _parse_factor_list(raw: str, lane_id: str) -> list[str]:
    if raw.strip().lower() == "auto":
        load_lane_factors(lane_id)
        return list_factors_for_lane(lane_id)
    names = [part.strip() for part in raw.split(",") if part.strip()]
    load_lane_factors(lane_id)
    missing = [name for name in names if name not in list_factors_for_lane(lane_id)]
    if missing:
        raise ValueError(f"unknown or unavailable factor(s): {', '.join(sorted(missing))}")
    return names


def _load_panel(
    lane: LaneContext,
    window_start: str,
    window_end: str,
    symbols: list[str],
) -> pd.DataFrame:
    reader = WarehouseReader()
    universe_cfg = lane.config.get("universe", {})
    if use_rolling_universe(universe_cfg):
        candidates = sorted(reader.get_present_symbols())
        raw, _, _union = prepare_rolling_liquidity_backtest_cached(
            reader,
            candidates,
            window_start,
            window_end,
            universe_cfg,
        )
    else:
        raw = reader.load_daily_extended(symbols, window_start, window_end)
    if raw.empty:
        return raw
    return DataCleaner().process(raw)


def _resolve_symbols(lane: LaneContext, window_end: str) -> list[str]:
    universe_cfg = lane.config.get("universe", {})
    if symbols := universe_cfg.get("symbols"):
        return list(symbols)
    return select_universe(universe_cfg, end_date=window_end)


def _matrix_from_worker(
    worker: BacktestWorker,
    factor_names: list[str],
    panel: pd.DataFrame,
) -> pd.DataFrame:
    wide = worker.compute_factors(
        factor_names,
        panel,
        lane_id=None,
        use_cache=False,
    )
    if wide.empty:
        return pd.DataFrame(columns=["date", "symbol", *factor_names])
    out = wide.reset_index()
    out["date"] = pd.to_datetime(out["date"])
    return out


def run_materialize(
    lane_id: str,
    *,
    factors: str = "auto",
    start: str,
    end: str,
    refresh_factors: bool = False,
    warehouse_snapshot_id_override: str | None = None,
    config_root: Path | None = None,
) -> int:
    setup_service_logging("research", lane_id=lane_id)
    root = config_root or project_root()
    lane = LaneContext.from_config(lane_id, config_root=root)
    ok, message = lane.preflight_data()
    if not ok:
        logger.error(message)
        return 1

    try:
        factor_names = _parse_factor_list(factors, lane_id)
    except ValueError as exc:
        logger.error(str(exc))
        return 2

    snap = warehouse_snapshot_id_override or warehouse_snapshot_id()
    if not snap:
        logger.error("warehouse_snapshot_id missing from warehouse manifest")
        return 3

    paths = StoragePaths.from_env()
    if (
        not refresh_factors
        and cache_hit(lane_id, factor_names, snap, paths=paths)
    ):
        logger.info(f"factor cache hit for lane={lane_id} snapshot={snap}")
        return 0

    try:
        paths.ensure_ssd_mounted()
        symbols = _resolve_symbols(lane, end)
        panel = _load_panel(lane, start, end, symbols)
    except FileNotFoundError as exc:
        logger.error(str(exc))
        return 4

    if panel.empty:
        logger.error("empty price panel from warehouse")
        return 5

    worker = BacktestWorker.from_defaults(config_root=root)
    matrix = _matrix_from_worker(worker, factor_names, panel)
    if matrix.empty:
        logger.error("materialize produced empty factor matrix")
        return 6

    out = write_materialized_cache(
        lane_id,
        matrix,
        factor_names=factor_names,
        warehouse_snapshot_id=snap,
        window_start=start,
        window_end=end,
        paths=paths,
    )
    logger.info(
        f"materialized {len(factor_names)} factors for lane={lane_id} "
        f"rows={len(matrix)} manifest={out}"
    )
    return 0
