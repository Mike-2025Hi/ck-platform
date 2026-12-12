import json
from unittest.mock import patch

import pandas as pd
import pytest

from ck_research.factor_cache import write_materialized_cache
from ck_research.worker import BacktestWorker


@pytest.fixture
def cache_env(monkeypatch, tmp_path):
    ssd = tmp_path / "ssd"
    runtime = tmp_path / "runtime"
    ssd.mkdir()
    runtime.mkdir()
    monkeypatch.setenv("CK_SSD_ROOT", str(ssd))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    manifest = ssd / "warehouse" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps({"warehouse_snapshot_id": "snap-readthrough"}),
        encoding="utf-8",
    )
    return tmp_path


def _synthetic_panel() -> pd.DataFrame:
    rows = []
    for i in range(60):
        day = f"2024-01-{i % 28 + 1:02d}"
        for sym, base in [("600519.SH", 100.0), ("000001.SZ", 50.0)]:
            rows.append({
                "date": day,
                "symbol": sym,
                "open": base + i * 0.1,
                "high": base + 1 + i * 0.1,
                "low": base - 1 + i * 0.1,
                "close": base + i * 0.1,
                "volume": 1e6 + i * 1000,
                "amount": 1e8,
                "_limit_status": "normal",
                "_is_st": False,
                "_is_corrupt": False,
            })
    return pd.DataFrame(rows)


TIER1 = ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"]


def _seed_cache(panel: pd.DataFrame) -> None:
    worker = BacktestWorker(top_k=1)
    wide = worker.compute_factors(TIER1, panel, use_cache=False)
    write_materialized_cache(
        "trend",
        wide.reset_index(),
        factor_names=TIER1,
        warehouse_snapshot_id="snap-readthrough",
        window_start="2024-01-01",
        window_end="2024-02-28",
    )


def test_second_combo_skips_factor_compute_when_cache_hit(cache_env):
    panel = _synthetic_panel()
    _seed_cache(panel)

    compute_calls = {"count": 0}
    original = BacktestWorker._compute_factors_live

    def spy(self, factor_names, price_data):
        compute_calls["count"] += len(factor_names)
        return original(self, factor_names, price_data)

    combos = [
        {
            "combo_id": "combo-a",
            "strategy_id": "trend",
            "factors": TIER1[:3],
        },
        {
            "combo_id": "combo-b",
            "strategy_id": "trend",
            "factors": TIER1,
        },
    ]
    worker = BacktestWorker(top_k=1)

    with patch.object(BacktestWorker, "_compute_factors_live", spy):
        worker.evaluate(combos[0], "2024-01-01", "2024-02-28", panel)
        first_count = compute_calls["count"]
        worker.evaluate(combos[1], "2024-01-01", "2024-02-28", panel)
        second_count = compute_calls["count"]

    assert first_count == 0
    assert second_count == 0


def test_missing_factor_column_falls_back_to_compute(cache_env):
    panel = _synthetic_panel()
    worker = BacktestWorker(top_k=1)
    partial = TIER1[:3]
    wide = worker.compute_factors(partial, panel, use_cache=False)
    write_materialized_cache(
        "trend",
        wide.reset_index(),
        factor_names=partial,
        warehouse_snapshot_id="snap-readthrough",
        window_start="2024-01-01",
        window_end="2024-02-28",
    )

    compute_calls: list[str] = []
    original = BacktestWorker._compute_factors_live

    def spy(self, factor_names, price_data):
        compute_calls.extend(factor_names)
        return original(self, factor_names, price_data)

    combo = {
        "combo_id": "combo-miss",
        "strategy_id": "trend",
        "factors": TIER1,
    }
    worker = BacktestWorker(top_k=1)
    with patch.object(BacktestWorker, "_compute_factors_live", spy):
        worker.evaluate(combo, "2024-01-01", "2024-02-28", panel)

    assert set(compute_calls) == {"aroon_oscillator"}
