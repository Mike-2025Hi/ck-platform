#!/usr/bin/env python3
"""tier1 factor marginal + IC across 3 windows (research only)."""
from __future__ import annotations

import json

import pandas as pd
from ck_contracts.config_loader import load_yaml

from ck_research.analyze.ic import analyze_ic_from_panel
from ck_research.analyze.marginal import compute_marginal
from ck_research.lane import LaneContext, project_root
from ck_research.rebalance import resolve_execution_config
from ck_research.runner import _load_price_data, _resolve_symbols
from ck_research.worker import BacktestWorker

TIER1 = {
    "combo_id": "tier1-aroon-oos",
    "strategy_id": "trend",
    "factors": ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"],
    "scoring_mode": "percentile",
    "source": "pinned",
}
WINDOWS = {
    "IS_2020_2024": ("2020-01-01", "2024-12-31"),
    "OOS_2025_H1": ("2025-01-01", "2025-06-30"),
    "OOS_2025_H2": ("2025-07-01", "2026-06-12"),
}


def main() -> int:
    root = project_root()
    lane = LaneContext.from_config("trend", config_root=root)
    grid_cfg = load_yaml(lane.lane_config_path.parent / "e2e_final.yaml")
    defaults = load_yaml(root / "config" / "research" / "defaults.yaml")
    symbols = _resolve_symbols(lane, grid_cfg)
    base = BacktestWorker.from_defaults(config_root=root)
    worker = BacktestWorker(
        initial_capital=base.initial_capital,
        commission_rate=base.commission_rate,
        slippage_rate=base.slippage_rate,
        top_k=8,
        workers=1,
        lane_config=lane.config,
        grid_config=grid_cfg,
        execution=resolve_execution_config(
            {},
            grid_cfg=grid_cfg,
            lane_cfg=lane.config,
            defaults=defaults.get("execution", {}),
        ),
    )

    report: dict = {"combo": TIER1, "windows": {}}
    for wname, (start, end) in WINDOWS.items():
        print(f"running {wname}...", flush=True)
        price, uni = _load_price_data(lane, start, end, symbols)
        panel = price.copy()
        panel["date"] = pd.to_datetime(panel["date"])
        full = worker.evaluate(TIER1, start, end, price, universe_by_date=uni)
        marg = compute_marginal(worker, TIER1, start, end, price, universe_by_date=uni)
        factor_ic: dict = {}
        for fac in TIER1["factors"]:
            fv = worker.compute_factors([fac], panel, lane_id="trend")
            ic = analyze_ic_from_panel(panel, fv, scoring_mode="raw")
            factor_ic[fac] = {
                "ic_mean": round(ic["ic_mean"], 4),
                "ic_ir": round(ic["ic_ir"], 4),
                "quintile_spread": round(ic["quintile_spread"], 6),
            }
        report["windows"][wname] = {
            "full_metrics": {
                k: round(float(full.metrics.get(k, 0)), 4)
                for k in ("total_return", "sharpe", "max_dd")
            },
            "marginal": marg["contributions"],
            "factor_ic": factor_ic,
        }

    out = (
        lane.runs_root
        / "2026-06-14T170144Z_regime_ab_compare"
        / "tier1_factor_analysis.json"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"saved {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
