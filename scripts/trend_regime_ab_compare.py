#!/usr/bin/env python3
"""A/B compare baseline vs MA20-breadth regime filter for trend combos (research only)."""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from ck_contracts.config_loader import load_yaml
from ck_contracts.logging import setup_service_logging
from loguru import logger

from ck_research.lane import LaneContext, project_root
from ck_research.rebalance import get_rebalance_dates, resolve_execution_config
from ck_research.regime import compute_ma20_breadth_series
from ck_research.runner import _load_price_data, _resolve_symbols, evaluate_combos
from ck_research.worker import BacktestWorker

TIER1_ID = "tier1-aroon-oos"
IS_RUN_ID = "2026-06-14T23_00_e2e_final"
OOS_H2_RUN_ID = "2026-06-14T14_39_oos_eval"
TRAIN_FOR_OOS_H2 = "2026-06-14T14_32_e2e_final"

WINDOWS = {
    "IS_2020_2024": ("2020-01-01", "2024-12-31"),
    "OOS_2025_H1": ("2025-01-01", "2025-06-30"),
    "OOS_2025_H2": ("2025-07-01", "2026-06-12"),
}


@dataclass(frozen=True)
class ComboRef:
    combo_id: str
    cohort: str
    factors: list[str]
    scoring_mode: str
    source_run: str


def _load_manifest_combos(run_dir: Path) -> dict[str, dict]:
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    combos = manifest.get("combos") or []
    return {c["combo_id"]: c for c in combos}


def _combo_ref(combo: dict, *, cohort: str, source_run: str) -> ComboRef:
    return ComboRef(
        combo_id=str(combo["combo_id"]),
        cohort=cohort,
        factors=list(combo.get("factors") or []),
        scoring_mode=str(combo.get("scoring_mode", "raw")),
        source_run=source_run,
    )


def select_full_cohort(lane: LaneContext) -> list[ComboRef]:
    runs = lane.runs_root
    is_dir = runs / IS_RUN_ID
    h2_dir = runs / OOS_H2_RUN_ID
    train_h2_dir = runs / TRAIN_FOR_OOS_H2

    is_map = _load_manifest_combos(is_dir)
    is_results = pd.read_parquet(is_dir / "results.parquet")
    is_top = is_results.sort_values("sharpe", ascending=False).head(10)

    h2_results = pd.read_parquet(h2_dir / "results.parquet")
    h2_top_ids = list(h2_results.sort_values("total_return", ascending=False)["combo_id"])
    train_map = _load_manifest_combos(train_h2_dir)

    refs: dict[str, ComboRef] = {}

    if TIER1_ID in is_map:
        refs[TIER1_ID] = _combo_ref(is_map[TIER1_ID], cohort="tier1", source_run=IS_RUN_ID)

    for combo_id in is_top["combo_id"]:
        if combo_id in is_map:
            refs[str(combo_id)] = _combo_ref(
                is_map[str(combo_id)],
                cohort="top10_is_sharpe",
                source_run=IS_RUN_ID,
            )

    for combo_id in h2_top_ids:
        cid = str(combo_id)
        if cid in train_map:
            refs[cid] = _combo_ref(
                train_map[cid],
                cohort="top10_oos_h2_return",
                source_run=TRAIN_FOR_OOS_H2,
            )

    ordered = [refs[TIER1_ID]] if TIER1_ID in refs else []
    for cohort in ("top10_is_sharpe", "top10_oos_h2_return"):
        for ref in refs.values():
            if ref.cohort == cohort and ref.combo_id not in {r.combo_id for r in ordered}:
                ordered.append(ref)
    return ordered


def _combo_dict(ref: ComboRef, *, regime: bool) -> dict:
    combo = {
        "combo_id": ref.combo_id,
        "strategy_id": "trend",
        "factors": ref.factors,
        "scoring_mode": ref.scoring_mode,
        "cohort": ref.cohort,
    }
    if regime:
        combo["regime_filter"] = {"enabled": True, "ma20_breadth_min": 0.5}
    return combo


def _build_worker(lane: LaneContext, grid_cfg: dict) -> BacktestWorker:
    root = project_root()
    defaults = load_yaml(root / "config" / "research" / "defaults.yaml")
    base = BacktestWorker.from_defaults(config_root=root)
    return BacktestWorker(
        initial_capital=base.initial_capital,
        commission_rate=base.commission_rate,
        slippage_rate=base.slippage_rate,
        top_k=int(grid_cfg.get("top_k", 8)),
        workers=4,
        lane_config=lane.config,
        grid_config=grid_cfg,
        execution=resolve_execution_config(
            {},
            grid_cfg=grid_cfg,
            lane_cfg=lane.config,
            defaults=defaults.get("execution", {}),
        ),
    )


def run_comparison(lane_id: str = "trend", *, output_dir: Path | None = None) -> Path:
    setup_service_logging("research", lane_id=lane_id)
    root = project_root()
    lane = LaneContext.from_config(lane_id, config_root=root)
    grid_cfg = load_yaml(lane.lane_config_path.parent / "e2e_final.yaml")
    cohort = select_full_cohort(lane)
    logger.info(f"selected {len(cohort)} combos for A/B regime comparison")

    worker = _build_worker(lane, grid_cfg)
    symbols = _resolve_symbols(lane, grid_cfg)

    rows: list[dict] = []
    regime_stats: list[dict] = []

    for window_name, (start, end) in WINDOWS.items():
        logger.info(f"window={window_name} loading price {start}..{end}")
        price_data, universe_by_date = _load_price_data(lane, start, end, symbols)
        if price_data.empty:
            logger.error(f"empty price data for {window_name}")
            continue

        panel = price_data.copy()
        panel["date"] = pd.to_datetime(panel["date"])
        trading_dates = pd.DatetimeIndex(sorted(panel["date"].unique()))
        rebalance = get_rebalance_dates(trading_dates, worker.execution.rebalance_freq)
        breadth = compute_ma20_breadth_series(panel, rebalance, universe_by_date=universe_by_date)
        off_weeks = int((breadth < 0.5).sum()) if not breadth.empty else 0
        regime_stats.append({
            "window": window_name,
            "rebalance_weeks": len(breadth),
            "off_weeks": off_weeks,
            "off_pct": round(off_weeks / len(breadth) * 100, 1) if len(breadth) else 0.0,
            "avg_breadth": round(float(breadth.mean()), 3) if not breadth.empty else None,
        })

        for regime in (False, True):
            variant = "regime_on" if regime else "baseline"
            logger.info(f"window={window_name} variant={variant} evaluating {len(cohort)} combos")
            combos = [_combo_dict(ref, regime=regime) for ref in cohort]
            results = evaluate_combos(
                worker,
                combos,
                start,
                end,
                price_data,
                universe_by_date=universe_by_date,
            )
            for ref, result in zip(cohort, results, strict=True):
                m = result.metrics
                buys = sum(1 for t in result.trades if t["side"] == "buy")
                sells = sum(1 for t in result.trades if t["side"] == "sell")
                rows.append({
                    "window": window_name,
                    "variant": variant,
                    "combo_id": ref.combo_id,
                    "cohort": ref.cohort,
                    "factors": ref.factors,
                    "scoring_mode": ref.scoring_mode,
                    "total_return": round(float(m.get("total_return", 0.0)), 6),
                    "sharpe": round(float(m.get("sharpe", 0.0)), 6),
                    "ann_return": round(float(m.get("ann_return", 0.0)), 6),
                    "max_dd": round(float(m.get("max_dd", 0.0)), 6),
                    "total_trades": int(m.get("total_trades", 0)),
                    "buy_trades": buys,
                    "sell_trades": sells,
                })

    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    out_root = output_dir or (lane.runs_root / f"{ts}_regime_ab_compare")
    out_root.mkdir(parents=True, exist_ok=True)

    df = pd.DataFrame(rows)
    df.to_parquet(out_root / "results.parquet", index=False)
    df.to_csv(out_root / "results.csv", index=False)

    manifest = {
        "mode": "regime_ab_compare",
        "created_at": ts,
        "lane_id": lane_id,
        "n_combos": len(cohort),
        "windows": WINDOWS,
        "regime_filter": {"enabled": True, "ma20_breadth_min": 0.5, "action": "skip_new_buys"},
        "cohort": [ref.__dict__ for ref in cohort],
        "regime_stats": regime_stats,
    }
    (out_root / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    logger.info(f"comparison written: {out_root}")
    return out_root


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Trend regime filter A/B comparison")
    parser.add_argument("--lane", default="trend")
    parser.add_argument("--output-dir", default=None)
    args = parser.parse_args(argv)
    out = run_comparison(args.lane, output_dir=Path(args.output_dir) if args.output_dir else None)
    print(f"output: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
