"""Grid and OOS run orchestration."""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import pandas as pd
from ck_contracts.config_loader import load_yaml
from ck_contracts.logging import setup_service_logging
from ck_contracts.paths import StoragePaths
from ck_data.cleaner import DataCleaner
from ck_data.warehouse import WarehouseReader
from loguru import logger

from ck_research.factor_cache import cache_hit
from ck_research.factors.base import list_factors_for_lane, load_lane_factors
from ck_research.grid_seed import grid_seed_combos
from ck_research.kb import FactorKB
from ck_research.lane import LaneContext, project_root
from ck_research.run_meta import build_run_manifest, warehouse_snapshot_id
from ck_research.preflight import run_preflight
from ck_research.rolling_universe import (
    prepare_rolling_liquidity_backtest_cached,
    use_rolling_universe,
)
from ck_research.rebalance import ExecutionConfig, resolve_execution_config
from ck_research.store import ResultStore
from ck_research.universe import select_universe
from ck_research.worker import BacktestWorker, EvalResult

E2E_KNOWN_DEVIATIONS = [
    "execution_timing: close_same_day",
    "sim limit_status hardcoded normal (P4 non-blocking)",
    "L2/L3 lookahead factor scan deferred",
]


def _worker_config(worker: BacktestWorker) -> dict:
    exec_cfg = worker.execution
    return {
        "initial_capital": worker.initial_capital,
        "commission_rate": worker.commission_rate,
        "slippage_rate": worker.slippage_rate,
        "top_k": worker.top_k,
        "workers": 1,
        "lane_config": worker.lane_config,
        "grid_config": worker.grid_config,
        "execution": {
            "rebalance_freq": exec_cfg.rebalance_freq,
            "top_k": exec_cfg.top_k,
            "buy_score_min": exec_cfg.buy_score_min,
            "sell_score_max": exec_cfg.sell_score_max,
            "max_buys_per_cycle": exec_cfg.max_buys_per_cycle,
            "position_ratio": exec_cfg.position_ratio,
        },
    }


def _evaluate_combo_task(args: tuple) -> EvalResult:
    combo, window_start, window_end, price_data, universe_by_date, worker_config = args
    exec_dict = worker_config.get("execution", {})
    lane_config = worker_config.get("lane_config", {})
    grid_config = worker_config.get("grid_config", {})
    base = {
        k: v
        for k, v in worker_config.items()
        if k not in {"execution", "lane_config", "grid_config"}
    }
    worker = BacktestWorker(
        **base,
        lane_config=lane_config,
        grid_config=grid_config,
        execution=ExecutionConfig(**exec_dict) if exec_dict else None,
    )
    return worker.evaluate(
        combo,
        window_start,
        window_end,
        price_data,
        universe_by_date=universe_by_date,
    )


def evaluate_combos(
    worker: BacktestWorker,
    combos: list[dict],
    window_start: str,
    window_end: str,
    price_data: pd.DataFrame,
    *,
    universe_by_date: dict[pd.Timestamp, set[str]] | None = None,
) -> list[EvalResult]:
    """Evaluate combos sequentially or in parallel (BT-3)."""
    if worker.workers <= 1 or len(combos) <= 1:
        return [
            worker.evaluate(
                combo,
                window_start,
                window_end,
                price_data,
                universe_by_date=universe_by_date,
            )
            for combo in combos
        ]

    config = _worker_config(worker)
    tasks = [
        (combo, window_start, window_end, price_data, universe_by_date, config)
        for combo in combos
    ]
    try:
        with ProcessPoolExecutor(max_workers=worker.workers) as pool:
            return list(pool.map(_evaluate_combo_task, tasks))
    except (PermissionError, OSError):
        with ThreadPoolExecutor(max_workers=worker.workers) as pool:
            return list(pool.map(_evaluate_combo_task, tasks))


def _load_price_data(
    lane: LaneContext,
    window_start: str,
    window_end: str,
    symbols: list[str],
) -> tuple[pd.DataFrame, dict[pd.Timestamp, set[str]] | None]:
    reader = WarehouseReader()
    universe_cfg = lane.config.get("universe", {})
    if use_rolling_universe(universe_cfg):
        candidates = sorted(reader.get_present_symbols())
        raw, universe_by_date, _union = prepare_rolling_liquidity_backtest_cached(
            reader,
            candidates,
            window_start,
            window_end,
            universe_cfg,
        )
    else:
        raw = reader.load_daily_extended(symbols, window_start, window_end)
        universe_by_date = None
    if raw.empty:
        return raw, universe_by_date
    return DataCleaner().process(raw), universe_by_date


def _resolve_symbols(lane: LaneContext, grid_cfg: dict) -> list[str]:
    if symbols := grid_cfg.get("symbols"):
        return list(symbols)
    if symbols := lane.config.get("universe", {}).get("symbols"):
        return list(symbols)
    end_date = grid_cfg.get("window", {}).get("end", "2024-06-30")
    return select_universe(lane.config.get("universe", {}), end_date=end_date)


def _resolve_grid_window(grid_cfg: dict) -> tuple[str, str]:
    sel = grid_cfg.get("selection_window") or {}
    if sel.get("train_start") and sel.get("train_end"):
        return str(sel["train_start"]), str(sel["train_end"])
    window = grid_cfg.get("window", {})
    return (
        str(window.get("start", "2024-01-01")),
        str(window.get("end", "2024-06-30")),
    )


def _resolve_max_combos(grid_cfg: dict, *, default: int = 10) -> int | None:
    raw = grid_cfg.get("max_combos", default)
    if raw is None:
        return None
    return int(raw)


def run_grid_baseline(
    lane_id: str,
    *,
    config_root: Path | None = None,
    grid_config_name: str = "grid.yaml",
    mode: str | None = None,
    workers: int | None = None,
) -> int:
    setup_service_logging("research", lane_id=lane_id)
    root = config_root or project_root()
    lane = LaneContext.from_config(lane_id, config_root=root)
    ok, message = lane.preflight_data()
    if not ok:
        logger.error(message)
        return 1

    grid_cfg = load_yaml(lane.lane_config_path.parent / grid_config_name)
    mode_label = mode or str(grid_cfg.get("mode", "grid_baseline"))
    window_start, window_end = _resolve_grid_window(grid_cfg)
    symbols = _resolve_symbols(lane, grid_cfg)
    max_combos = _resolve_max_combos(grid_cfg)
    load_lane_factors(lane_id)
    factor_pool = list_factors_for_lane(lane_id)

    n_days = max((pd.Timestamp(window_end) - pd.Timestamp(window_start)).days, 1)
    ok_mem, mem_msg = run_preflight(
        n_symbols=len(symbols),
        n_days=n_days,
        n_factors=max(len(factor_pool), 1),
        max_memory_mb=int(grid_cfg.get("max_memory_mb", 4096)),
    )
    if not ok_mem:
        logger.error(mem_msg)
        return 5

    combos = grid_seed_combos(
        strategy_id=lane_id,
        factor_pool=factor_pool,
        min_factors=int(grid_cfg.get("min_factors", 2)),
        max_factors=int(grid_cfg.get("max_factors", 2)),
        max_combos=max_combos,
        pinned_combos=grid_cfg.get("pinned_combos"),
        exploratory_scoring_mode=str(grid_cfg.get("exploratory_scoring_mode", "raw")),
    )
    if not combos:
        logger.error("no grid combos generated")
        return 2

    kb = FactorKB(lane.kb_path)
    kb.reuse_grid_ids(combos)
    snap = warehouse_snapshot_id()
    cache_ok = bool(snap and cache_hit(lane_id, factor_pool, snap))
    materialize_window = grid_cfg.get("window", {})
    mat_start = materialize_window.get("start", window_start)
    mat_end = materialize_window.get("end", window_end)
    if grid_cfg.get("require_materialize") and not cache_ok:
        logger.error(
            "require_materialize=true but factor cache miss or stale; "
            "run: ck-research materialize --lane %s --factors auto --start %s --end %s",
            lane_id,
            mat_start,
            mat_end,
        )
        return 6
    if grid_cfg.get("materialize_before_grid") and not cache_ok:
        logger.warning(
            "materialize_before_grid=true but factor cache miss or stale; "
            "run: ck-research materialize --lane %s --factors auto --start %s --end %s",
            lane_id,
            mat_start,
            mat_end,
        )

    store = ResultStore(lane)
    store.write_progress({
        "phase": "running",
        "mode": mode_label,
        "n_combos": len(combos),
        "completed": 0,
        "window_start": window_start,
        "window_end": window_end,
    })

    try:
        StoragePaths.from_env().ensure_ssd_mounted()
        price_data, universe_by_date = _load_price_data(lane, window_start, window_end, symbols)
    except FileNotFoundError as exc:
        logger.error(str(exc))
        return 3

    if price_data.empty:
        logger.error("empty price data from warehouse")
        return 4

    worker = BacktestWorker.from_defaults(config_root=root)
    if workers is not None:
        worker.workers = max(1, workers)
    defaults = load_yaml(root / "config" / "research" / "defaults.yaml")
    worker = BacktestWorker(
        initial_capital=worker.initial_capital,
        commission_rate=worker.commission_rate,
        slippage_rate=worker.slippage_rate,
        top_k=int(grid_cfg.get("top_k", 10)),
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
    results = evaluate_combos(
        worker,
        combos,
        window_start,
        window_end,
        price_data,
        universe_by_date=universe_by_date,
    )
    for idx, combo in enumerate(combos, start=1):
        store.write_progress({
            "phase": "running",
            "mode": mode_label,
            "n_combos": len(combos),
            "completed": idx,
            "current_combo": combo["combo_id"],
        })

    config_path = lane.lane_config_path.parent / grid_config_name
    manifest_kwargs: dict = {
        "extra_config_paths": [config_path],
        "combos": combos,
    }
    if mode_label == "e2e_final" or grid_config_name == "e2e_final.yaml":
        manifest_kwargs["factor_pool"] = factor_pool
        manifest_kwargs["known_deviations"] = E2E_KNOWN_DEVIATIONS

    manifest = build_run_manifest(
        lane,
        mode=mode_label,
        window_start=window_start,
        window_end=window_end,
        n_combos=len(combos),
        n_success=sum(1 for r in results if r.metrics),
        **manifest_kwargs,
    )
    run_id = store.save_run(manifest, results)

    kb.add_combos(combos)
    kb.update_metrics(results)
    store.write_progress({
        "phase": "done",
        "mode": mode_label,
        "run_id": run_id,
        "n_combos": len(combos),
        "completed": len(combos),
    })
    logger.info(f"{mode_label} complete: {run_id}")
    return 0


def run_e2e_final(
    lane_id: str,
    *,
    config_root: Path | None = None,
    workers: int | None = None,
) -> int:
    """P4 final E2E grid — train window from e2e_final.yaml, require materialize."""
    return run_grid_baseline(
        lane_id,
        config_root=config_root,
        grid_config_name="e2e_final.yaml",
        mode="e2e_final",
        workers=workers,
    )


def run_oos(lane_id: str, *, config_root: Path | None = None) -> int:
    setup_service_logging("research", lane_id=lane_id)
    root = config_root or project_root()
    lane = LaneContext.from_config(lane_id, config_root=root)
    ok, message = lane.preflight_data()
    if not ok:
        logger.error(message)
        return 1

    oos_cfg = load_yaml(lane.lane_config_path.parent / "oos.yaml")
    window_start = oos_cfg.get("test_start", "2024-01-01")
    window_end = oos_cfg.get("test_end", "2024-06-30")
    grid_cfg = load_yaml(lane.lane_config_path.parent / "grid.yaml")
    symbols = _resolve_symbols(lane, grid_cfg)
    load_lane_factors(lane_id)
    factor_pool = list_factors_for_lane(lane_id)

    combos = grid_seed_combos(
        strategy_id=lane_id,
        factor_pool=factor_pool,
        min_factors=2,
        max_factors=2,
        max_combos=int(grid_cfg.get("max_combos", 5)),
    )
    if not combos:
        logger.error("no oos combos generated")
        return 2

    store = ResultStore(lane)
    try:
        price_data, universe_by_date = _load_price_data(lane, window_start, window_end, symbols)
    except FileNotFoundError as exc:
        logger.error(str(exc))
        return 3
    if price_data.empty:
        logger.error("empty price data for oos window")
        return 4

    worker = BacktestWorker.from_defaults(config_root=root)
    results = evaluate_combos(
        worker,
        combos,
        window_start,
        window_end,
        price_data,
        universe_by_date=universe_by_date,
    )
    manifest = build_run_manifest(
        lane,
        mode="oos",
        window_start=window_start,
        window_end=window_end,
        n_combos=len(combos),
        n_success=sum(1 for r in results if r.metrics),
        extra_config_paths=[lane.lane_config_path.parent / "oos.yaml"],
    )
    run_id = store.save_run(manifest, results)
    store.write_progress({
        "phase": "done",
        "mode": "oos",
        "run_id": run_id,
        "n_combos": len(combos),
        "completed": len(combos),
    })
    logger.info(f"oos complete: {run_id}")
    return 0
