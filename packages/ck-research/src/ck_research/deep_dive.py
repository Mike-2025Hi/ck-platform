"""Deep dive — extend a base combo with one factor and evaluate (BT-4)."""
from __future__ import annotations

import uuid
from pathlib import Path

from ck_contracts.config_loader import load_yaml
from ck_contracts.logging import setup_service_logging
from loguru import logger

from ck_research.factors.base import get_factor, load_lane_factors
from ck_research.kb import FactorKB
from ck_research.lane import LaneContext, project_root
from ck_research.runner import _load_price_data, _resolve_symbols
from ck_research.store import ResultStore
from ck_research.worker import BacktestWorker


def _base_combo_from_kb(kb: FactorKB, base_combo_id: str) -> dict | None:
    combo = kb.get_combo(base_combo_id)
    if combo is not None:
        return combo
    return None


def _base_combo_from_grid(lane: LaneContext, base_combo_id: str) -> dict | None:
    grid_cfg = load_yaml(lane.lane_config_path.parent / "grid.yaml")
    for pinned in grid_cfg.get("pinned_combos", []):
        if pinned.get("combo_id") == base_combo_id:
            return {
                "combo_id": base_combo_id,
                "strategy_id": lane.lane_id,
                "factors": list(pinned.get("factors", [])),
                "source": pinned.get("source", "pinned"),
                "scoring_mode": pinned.get("scoring_mode", "percentile"),
            }
    return None


def seed_deep_dive_combo(
    base_combo: dict,
    add_factor: str,
    *,
    scoring_mode: str | None = None,
) -> dict:
    factors = sorted(set(base_combo.get("factors", [])) | {add_factor})
    return {
        "combo_id": f"deep-dive-{uuid.uuid4().hex[:8]}",
        "strategy_id": base_combo.get("strategy_id", "trend"),
        "factors": factors,
        "source": "deep_dive",
        "scoring_mode": scoring_mode or base_combo.get("scoring_mode", "raw"),
        "base_combo_id": base_combo.get("combo_id"),
    }


def run_deep_dive(
    lane_id: str,
    *,
    base_combo_id: str,
    add_factor: str,
    config_root: Path | None = None,
) -> int:
    setup_service_logging("research", lane_id=lane_id)
    root = config_root or project_root()
    lane = LaneContext.from_config(lane_id, config_root=root)
    ok, message = lane.preflight_data()
    if not ok:
        logger.error(message)
        return 1

    load_lane_factors(lane_id)
    if get_factor(add_factor) is None:
        logger.error(f"unknown factor: {add_factor}")
        return 2

    kb = FactorKB(lane.kb_path)
    base_combo = _base_combo_from_kb(kb, base_combo_id) or _base_combo_from_grid(lane, base_combo_id)
    if base_combo is None:
        logger.error(f"base combo not found: {base_combo_id}")
        return 3

    combo = seed_deep_dive_combo(base_combo, add_factor)
    grid_cfg = load_yaml(lane.lane_config_path.parent / "grid.yaml")
    window_start = grid_cfg.get("window", {}).get("start", "2024-01-01")
    window_end = grid_cfg.get("window", {}).get("end", "2024-06-30")
    symbols = _resolve_symbols(lane, grid_cfg)

    try:
        price_data, universe_by_date = _load_price_data(lane, window_start, window_end, symbols)
    except FileNotFoundError as exc:
        logger.error(str(exc))
        return 4

    if price_data.empty:
        logger.error("empty price data from warehouse")
        return 5

    worker = BacktestWorker.from_defaults(config_root=root)
    worker.top_k = int(grid_cfg.get("top_k", 10))
    result = worker.evaluate(
        combo,
        window_start,
        window_end,
        price_data,
        universe_by_date=universe_by_date,
    )

    store = ResultStore(lane)
    manifest = {
        "mode": "deep_dive",
        "base_combo_id": base_combo_id,
        "add_factor": add_factor,
        "window_start": window_start,
        "window_end": window_end,
        "combos": [combo],
    }
    run_id = store.save_run(manifest, [result])
    kb.add_combos([combo])
    kb.update_metrics([result])

    store.write_progress({
        "phase": "done",
        "mode": "deep_dive",
        "run_id": run_id,
        "combo_id": combo["combo_id"],
        "base_combo_id": base_combo_id,
        "add_factor": add_factor,
    })
    logger.info(f"deep_dive complete: {combo['combo_id']} run={run_id}")
    return 0


def run_deep_dive_batch(
    lane_id: str,
    *,
    base_combo_id: str,
    add_factors: list[str],
    config_root: Path | None = None,
) -> int:
    factors = [f.strip() for f in add_factors if f.strip()]
    if not factors:
        logger.error("no factors in add_factors list")
        return 1

    for add_factor in factors:
        code = run_deep_dive(
            lane_id,
            base_combo_id=base_combo_id,
            add_factor=add_factor,
            config_root=config_root,
        )
        if code != 0:
            logger.error(f"deep_dive failed for factor {add_factor!r} (exit {code})")
            return code

    logger.info(
        f"deep_dive batch complete: {len(factors)} factor(s) for base={base_combo_id}"
    )
    return 0
