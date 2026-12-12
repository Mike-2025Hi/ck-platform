#!/usr/bin/env python3
"""Fixed-universe backtest micro-benchmark (R-26)."""
from __future__ import annotations

import time

import pandas as pd


def run_benchmark(*, max_seconds: float = 30.0) -> dict:
    t0 = time.perf_counter()
    from ck_research.factors.base import load_lane_factors
    from ck_research.worker import BacktestWorker

    load_lane_factors("trend")
    panel = pd.DataFrame([
        {
            "date": f"2024-01-{d:02d}",
            "symbol": sym,
            "open": 10.0,
            "high": 10.5,
            "low": 9.8,
            "close": 10.0 + d * 0.01,
            "volume": 100000,
            "amount": 1e6,
            "_limit_status": "normal",
            "_is_st": False,
            "_is_corrupt": False,
        }
        for sym in ("600519.SH", "000001.SZ")
        for d in range(1, 21)
    ])
    worker = BacktestWorker(workers=1)
    combo = {"combo_id": "bench", "strategy_id": "trend", "factors": ["momentum_20", "rsi_14"]}
    worker.evaluate(combo, "2024-01-01", "2024-01-20", panel)
    elapsed = time.perf_counter() - t0
    return {"elapsed_sec": round(elapsed, 3), "ok": elapsed <= max_seconds}


if __name__ == "__main__":
    result = run_benchmark()
    print(result)
    raise SystemExit(0 if result["ok"] else 1)
