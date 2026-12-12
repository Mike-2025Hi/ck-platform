"""score-batch tests."""
import json
from datetime import datetime

import pandas as pd

from ck_sim.score_batch import run_score_batch


def _seed_warehouse(tmp_path, symbols, *, amount_scale: float = 1.0):
    wh = tmp_path / "warehouse" / "daily" / "2026"
    wh.mkdir(parents=True)
    rows = []
    for sym in symbols:
        base_amount = amount_scale * (1 + int(sym[:6]))
        for i in range(30):
            rows.append({
                "symbol": sym,
                "date": f"2026-05-{i+1:02d}",
                "open": 10.0,
                "high": 11.0,
                "low": 9.0,
                "close": 10.0 + i * 0.1,
                "volume": 1000 + i,
                "amount": base_amount,
            })
    pd.DataFrame(rows).to_parquet(wh / "05.parquet", index=False)


def _fixed_may_datetime(monkeypatch):
    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 5, 30, 12, 0, 0)

    monkeypatch.setattr("ck_sim.score_batch.datetime", _FixedDatetime)


def test_score_batch_writes_rankings_and_versions(tmp_path, monkeypatch):
    symbols = [f"{i:06d}.SH" for i in range(1, 11)]
    _seed_warehouse(tmp_path, symbols)
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    _fixed_may_datetime(monkeypatch)
    monkeypatch.setattr(
        "ck_sim.score_batch.resolve_universe_symbols",
        lambda cfg, as_of: symbols,
    )

    run_score_batch("trend_main", top_n=5)

    rankings = json.loads(
        (runtime / "scores" / "trend_main" / "rankings.json").read_text(encoding="utf-8")
    )
    assert rankings["top_n"] == 5
    assert len(rankings["items"]) == 5
    assert rankings["items"][0]["rank"] == 1

    versions = json.loads((runtime / "versions.json").read_text(encoding="utf-8"))
    assert versions["scores"]["trend_main"]["rankings_count"] == 5
    assert versions["scores"]["trend_main"]["universe_size"] == 10

    latest = pd.read_parquet(runtime / "scores" / "trend_main" / "latest.parquet")
    assert len(latest) == 10
    assert latest["date"].nunique() == 1


def test_score_batch_uses_account_universe_and_percentile(tmp_path, monkeypatch):
    symbols = [f"{i:06d}.SH" for i in range(1, 11)]
    _seed_warehouse(tmp_path, symbols, amount_scale=1e6)
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    _fixed_may_datetime(monkeypatch)

    tier1_cfg = {
        "account_id": "trend_main",
        "combo_id": "tier1-aroon-oos",
        "factors": ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"],
        "lookback_days": 60,
        "universe": {
            "mode": "liquidity_top",
            "top_n": 5,
            "min_avg_amount": 0,
            "min_list_days": 20,
        },
    }

    class _FakeEngine:
        config = tier1_cfg

    monkeypatch.setattr("ck_sim.score_batch.SimEngine.from_account", lambda _: _FakeEngine())
    monkeypatch.setattr(
        "ck_sim.score_batch.resolve_universe_symbols",
        lambda cfg, as_of: symbols,
    )

    run_score_batch("trend_main", top_n=5)

    rankings = json.loads(
        (runtime / "scores" / "trend_main" / "rankings.json").read_text(encoding="utf-8")
    )
    assert rankings["combo_id"] == "tier1-aroon-oos"
    assert len(rankings["items"]) <= 5
    scores = [i["score"] for i in rankings["items"]]
    assert all(0 <= s <= 100 for s in scores)

    latest = pd.read_parquet(runtime / "scores" / "trend_main" / "latest.parquet")
    assert latest["date"].nunique() == 1
    assert all(0 <= s <= 100 for s in latest["score"])

    meta = json.loads((runtime / "scores" / "trend_main" / "meta.json").read_text(encoding="utf-8"))
    assert meta["combo_id"] == "tier1-aroon-oos"
    assert meta["universe_mode"] == "liquidity_top"
