"""BT-3: workers=1 vs workers=2 produce identical trades hash."""
from __future__ import annotations

import hashlib
import json

import pandas as pd

from ck_research.runner import evaluate_combos
from ck_research.worker import BacktestWorker


def _synthetic_panel() -> pd.DataFrame:
    rows = []
    for i in range(60):
        day = f"2024-01-{i % 28 + 1:02d}"
        rows.append({
            "date": day,
            "symbol": "600519.SH",
            "open": 100 + i * 0.1,
            "high": 101 + i * 0.1,
            "low": 99 + i * 0.1,
            "close": 100 + i * 0.1,
            "volume": 1e6 + i * 1000,
            "amount": 1e8,
            "_limit_status": "normal",
            "_is_st": False,
            "_is_corrupt": False,
        })
        rows.append({
            "date": day,
            "symbol": "000001.SZ",
            "open": 50 + i * 0.05,
            "high": 51 + i * 0.05,
            "low": 49 + i * 0.05,
            "close": 50 + i * 0.05,
            "volume": 2e6 + i * 500,
            "amount": 5e7,
            "_limit_status": "normal",
            "_is_st": False,
            "_is_corrupt": False,
        })
    return pd.DataFrame(rows)


def _trades_hash(trades: list[dict]) -> str:
    payload = json.dumps(trades, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def _combo_specs() -> list[dict]:
    return [
        {
            "combo_id": "tier1-aroon-oos",
            "strategy_id": "trend",
            "factors": ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"],
            "scoring_mode": "percentile",
        },
        {
            "combo_id": "momentum-rsi",
            "strategy_id": "trend",
            "factors": ["momentum_20", "rsi_14"],
            "scoring_mode": "raw",
        },
    ]


def test_workers_trades_hash_parity():
    price_data = _synthetic_panel()
    combos = _combo_specs()
    window_start = "2024-01-01"
    window_end = "2024-02-28"

    worker1 = BacktestWorker(top_k=1, workers=1)
    results1 = evaluate_combos(
        worker1,
        combos,
        window_start,
        window_end,
        price_data,
    )
    hash1 = _trades_hash([t for r in results1 for t in r.trades])

    worker2 = BacktestWorker(top_k=1, workers=2)
    results2 = evaluate_combos(
        worker2,
        combos,
        window_start,
        window_end,
        price_data,
    )
    hash2 = _trades_hash([t for r in results2 for t in r.trades])

    assert hash1 == hash2
    assert hash1
    assert all(r.metrics.get("total_trades", 0) >= 1 for r in results1)
