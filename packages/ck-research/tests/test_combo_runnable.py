import pandas as pd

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


def test_tier1_combo_synthetic_backtest():
    worker = BacktestWorker(top_k=1)
    combo = {
        "combo_id": "tier1-aroon-oos",
        "strategy_id": "trend",
        "factors": ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"],
    }
    price_data = _synthetic_panel()
    result = worker.evaluate(combo, "2024-01-01", "2024-02-28", price_data)
    assert result.metrics.get("total_trades", 0) >= 1
