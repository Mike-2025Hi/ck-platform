#!/usr/bin/env python3
"""OOS evaluation stub — pick top-N train combos and evaluate on OOS window."""
from __future__ import annotations

import argparse
import json

import pandas as pd
from ck_contracts.config_loader import load_yaml
from ck_contracts.logging import setup_service_logging
from loguru import logger

from ck_research.kb import FactorKB
from ck_research.lane import LaneContext, project_root
from ck_research.run_meta import build_run_manifest
from ck_research.runner import _load_price_data, _resolve_symbols, evaluate_combos
from ck_research.store import ResultStore
from ck_research.worker import BacktestWorker


def _load_train_results(lane: LaneContext, train_run_id: str) -> pd.DataFrame:
    path = lane.runs_root / train_run_id / "results.parquet"
    if not path.exists():
        raise FileNotFoundError(f"train results not found: {path}")
    return pd.read_parquet(path)


def _combo_lookup(lane: LaneContext, train_run_id: str) -> dict[str, dict]:
    manifest_path = lane.runs_root / train_run_id / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    combos = manifest.get("combos") or []
    if combos:
        return {c["combo_id"]: c for c in combos}
    kb = FactorKB(lane.kb_path)
    return {row["combo_id"]: row.to_dict() for _, row in kb.get_all().iterrows()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OOS top-N evaluation (E2E-FINAL-11)")
    parser.add_argument("--lane", default="trend")
    parser.add_argument("--train-run-id", required=True)
    parser.add_argument("--top-n", type=int, default=5)
    parser.add_argument("--config", default="e2e_final.yaml")
    parser.add_argument("--dry-run", action="store_true", help="List top combos only")
    args = parser.parse_args(argv)

    setup_service_logging("research", lane_id=args.lane)
    root = project_root()
    lane = LaneContext.from_config(args.lane, config_root=root)
    cfg_path = lane.lane_config_path.parent / args.config
    cfg = load_yaml(cfg_path)
    sel = cfg.get("selection_window", {})
    oos_start = sel.get("oos_start", "2025-07-01")
    oos_end = sel.get("oos_end", cfg.get("window", {}).get("end", "2026-06-12"))

    results = _load_train_results(lane, args.train_run_id)
    if "total_return" not in results.columns:
        logger.error("train results missing total_return column")
        return 1

    ranked = results.sort_values("total_return", ascending=False).head(args.top_n)
    combo_map = _combo_lookup(lane, args.train_run_id)
    selected = []
    for combo_id in ranked["combo_id"]:
        if combo_id in combo_map:
            selected.append(combo_map[combo_id])

    print(f"Top-{args.top_n} train combos for OOS {oos_start}→{oos_end}:")
    for row in ranked.itertuples():
        print(f"  {row.combo_id}: total_return={getattr(row, 'total_return', 'n/a')}")

    if args.dry_run:
        return 0

    if not selected:
        logger.error("no combo definitions found for top-N selection")
        return 2

    symbols = _resolve_symbols(lane, cfg)
    price_data, universe_by_date = _load_price_data(lane, oos_start, oos_end, symbols)
    if price_data.empty:
        logger.error("empty OOS price data")
        return 3

    worker = BacktestWorker.from_defaults(config_root=root)
    worker.top_k = int(cfg.get("top_k", 8))
    eval_results = evaluate_combos(
        worker,
        selected,
        oos_start,
        oos_end,
        price_data,
        universe_by_date=universe_by_date,
    )

    store = ResultStore(lane)
    manifest = build_run_manifest(
        lane,
        mode="oos_eval",
        window_start=oos_start,
        window_end=oos_end,
        n_combos=len(selected),
        n_success=sum(1 for r in eval_results if r.metrics),
        extra_config_paths=[cfg_path],
        combos=selected,
    )
    manifest["train_run_id"] = args.train_run_id
    manifest["selection"] = {"top_n": args.top_n, "metric": "total_return"}
    run_id = store.save_run(manifest, eval_results)
    logger.info(f"OOS eval complete: {run_id}")
    print(f"OOS run_id: {run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
