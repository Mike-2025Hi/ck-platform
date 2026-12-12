"""Generate a tiny fictional run for route tests, outside the repository."""
import gzip
import json

import pandas as pd
import pytest


@pytest.fixture(autouse=True)
def synthetic_research_run(request, monkeypatch, tmp_path):
    mod = request.module
    if not hasattr(mod, "FIXTURE_ROOT") or not hasattr(mod, "RUN_ID"):
        return
    root = tmp_path / "mock_backtest"
    monkeypatch.setattr(mod, "FIXTURE_ROOT", root)
    run = root / "lanes" / mod.LANE_ID / "runs" / mod.RUN_ID
    (run / "details").mkdir(parents=True)
    dates = pd.date_range("2024-01-02", periods=4).strftime("%Y-%m-%d").tolist()
    window = {"window_start": dates[0], "window_end": dates[-1]}
    manifest = dict(window, lane_id=mod.LANE_ID, mode="e2e_final", n_combos=2,
                    validation_status="pending", created_at="2024-06-01T10:00:00Z",
                    selection_window=dict(train_start=dates[0], train_end=dates[1],
                                          oos_start=dates[2], oos_end=dates[3]))
    (run / "manifest.json").write_text(json.dumps(manifest))
    rows = []
    for index in (1, 2):
        cid = f"c{index}"
        combo = dict(combo_id=cid, strategy_id=mod.LANE_ID, scoring_mode="raw",
                     factors=["momentum_20", "rsi_14"][:index])
        metrics = dict(total_return=0.01 * index, total_trades=4, sharpe=0.3 * index,
                       ann_return=0.1, max_dd=-0.1)
        for segment in ("is", "oos"):
            for field in ("sharpe", "ann_return", "max_dd"):
                metrics[f"{segment}_{field}"] = metrics[field]
        trades = [dict(date=day, symbol="TEST", side="sell" if i % 2 else "buy",
                       quantity=100, price=10 + i * index, commission=5)
                  for i, day in enumerate(dates)]
        with gzip.open(run / "details" / f"{cid}.json.gz", "wt") as stream:
            json.dump(dict(combo, metrics=metrics, trades=trades), stream)
        rows.append({**combo, **window, **metrics})
    pd.DataFrame(rows).to_parquet(run / "results.parquet", index=False)
