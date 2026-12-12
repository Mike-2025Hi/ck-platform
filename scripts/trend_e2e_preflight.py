#!/usr/bin/env python3
"""P4 preflight — report combo count, period, universe; user gate before long grid."""
from __future__ import annotations

import argparse
import math
import sys

from ck_contracts.config_loader import load_yaml
from ck_contracts.paths import StoragePaths
from ck_data.manifest import read_manifest
from ck_research.factor_cache import cache_hit, read_manifest as read_factor_manifest
from ck_research.factors.base import list_factors_for_lane, load_lane_factors
from ck_research.grid_seed import grid_seed_combos
from ck_research.lane import LaneContext, project_root
from ck_research.run_meta import warehouse_snapshot_id


KNOWN_DEVIATIONS = [
    "execution_timing: close_same_day",
    "sim limit_status hardcoded normal (P4 non-blocking)",
    "L2/L3 lookahead factor scan deferred",
]


def _combo_count(n: int, min_k: int, max_k: int) -> int:
    total = 0
    for k in range(min_k, max_k + 1):
        if k <= n:
            total += math.comb(n, k)
    return total


def _format_universe(universe: dict) -> str:
    parts = [
        f"mode={universe.get('mode', 'unknown')}",
        f"top_n={universe.get('top_n', '?')}",
        f"rolling_weekly={universe.get('rolling_weekly', False)}",
        f"min_avg_amount={universe.get('min_avg_amount', '?')}",
        f"exclude_st={universe.get('exclude_st', True)}",
    ]
    return ", ".join(parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Trend E2E final preflight (user gate)")
    parser.add_argument("--lane", default="trend")
    parser.add_argument("--config", default="e2e_final.yaml")
    args = parser.parse_args(argv)

    root = project_root()
    lane = LaneContext.from_config(args.lane, config_root=root)
    cfg_path = lane.lane_config_path.parent / args.config
    if not cfg_path.exists():
        print(f"ERROR: config not found: {cfg_path}", file=sys.stderr)
        return 1

    cfg = load_yaml(cfg_path)
    load_lane_factors(args.lane)
    if str(cfg.get("factor_pool", "auto")).lower() == "auto":
        factor_names = list_factors_for_lane(args.lane)
    else:
        factor_names = list(cfg.get("factor_pool", []))

    min_f = int(cfg.get("min_factors", 3))
    max_f = int(cfg.get("max_factors", 4))
    n_factors = len(factor_names)
    combo_count = _combo_count(n_factors, min_f, max_f)
    pinned = cfg.get("pinned_combos") or []
    pinned_ids = [p.get("combo_id") for p in pinned]

    combos = grid_seed_combos(
        strategy_id=args.lane,
        factor_pool=factor_names,
        min_factors=min_f,
        max_factors=max_f,
        max_combos=cfg.get("max_combos"),
        pinned_combos=pinned,
        exploratory_scoring_mode=str(cfg.get("exploratory_scoring_mode", "raw")),
    )

    window = cfg.get("window", {})
    sel = cfg.get("selection_window", {})
    universe = lane.config.get("universe", {})

    snap = warehouse_snapshot_id()
    wh_manifest = read_manifest(StoragePaths.from_env())
    last_date = wh_manifest.get("latest_trade_date") or wh_manifest.get("last_success_date")
    cache_status = "MISS"
    if snap and cache_hit(args.lane, factor_names, snap):
        cache_status = "HIT"
    factor_manifest = read_factor_manifest(args.lane)
    cache_path = StoragePaths.from_env().backtest_root / "lanes" / args.lane / "factors"

    ok_preflight, preflight_msg = lane.preflight_data()

    print("=== Trend E2E Final Preflight ===")
    print(f"Lane: {args.lane}")
    print(f"Config: {cfg_path.name}")
    print(f"Factors ({n_factors}): {', '.join(factor_names)}")
    print(f"Combos: {combo_count} (min={min_f}, max={max_f}) + {len(pinned)} pinned → {len(combos)} total after dedup")
    if pinned_ids:
        print(f"Pinned: {', '.join(str(x) for x in pinned_ids)}")
    print(
        f"Period: train {sel.get('train_start', window.get('start'))}→{sel.get('train_end')} "
        f"(grid) + OOS {sel.get('oos_start')}→{sel.get('oos_end')}"
    )
    print(f"Universe: {_format_universe(universe)}")
    print("Compliance: T1/T2/T3/S1/O6 required PASS after audit")
    print("Known deviations:")
    for item in KNOWN_DEVIATIONS:
        print(f"  - {item}")
    print(f"Warehouse last_date: {last_date or 'unknown'}")
    print(f"warehouse_snapshot_id: {snap or 'missing'}")
    print(f"Materialize cache: {cache_status} at {cache_path}")
    if factor_manifest:
        print(f"  manifest factors: {len(factor_manifest.get('factors', []))}")
        print(f"  manifest window: {factor_manifest.get('window_start')}→{factor_manifest.get('window_end')}")
    print(f"lane.preflight_data(): {'OK' if ok_preflight else 'FAIL'} — {preflight_msg}")
    print(f"require_materialize: {cfg.get('require_materialize', False)}")
    est_rows = n_factors * int(universe.get("top_n", 800)) * 380
    est_gb = est_rows * 16 / (1024**3)
    est_hours = max(len(combos) * 2 / 3600, 0.1)
    print(f"Estimated: ~{est_gb:.1f} GB factor panel, ~{est_hours:.1f} h grid (workers=1, rough)")
    print()
    print("ACTION REQUIRED: reply to confirm before running E2E grid.")
    return 0 if ok_preflight else 2


if __name__ == "__main__":
    raise SystemExit(main())
