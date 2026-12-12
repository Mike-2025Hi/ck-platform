"""Warehouse quote fallback tests."""
import json

import pandas as pd
from fastapi.testclient import TestClient

from ck_web.app import app
from ck_web.warehouse_quote import load_warehouse_snapshots, merge_quote_fields


def test_merge_quote_fields_warehouse_fallback():
    wh = {"560460.SH": {"price": 1.08, "change_pct": -0.5, "date": "2026-06-12"}}
    out = merge_quote_fields("560460.SH", quotes={}, warehouse=wh)
    assert out["price"] == 1.08
    assert out["change_pct"] == -0.5
    assert out["price_source"] == "warehouse"


def test_rankings_warehouse_fallback(tmp_path, monkeypatch):
    wh = tmp_path / "warehouse" / "daily" / "2026"
    wh.mkdir(parents=True)
    pd.DataFrame([
        {
            "symbol": "560460.SH",
            "date": "2026-06-12",
            "close": 1.08,
            "preclose": 1.09,
            "pct_chg": -0.92,
        },
    ]).to_parquet(wh / "06.parquet", index=False)

    runtime = tmp_path / "runtime"
    scores_dir = runtime / "scores" / "trend_main"
    scores_dir.mkdir(parents=True)
    (runtime / "market").mkdir(parents=True)
    (scores_dir / "rankings.json").write_text(
        json.dumps({
            "account_id": "trend_main",
            "top_n": 1,
            "items": [{"rank": 1, "symbol": "560460.SH", "score": 0.5}],
        }),
        encoding="utf-8",
    )
    (runtime / "market" / "quotes.json").write_text(
        json.dumps({"updated_at": "x", "quotes": {}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))

    client = TestClient(app)
    resp = client.get("/api/sim/accounts/trend_main/rankings")
    assert resp.status_code == 200
    item = resp.json()["items"][0]
    assert item["price"] == 1.08
    assert item["price_source"] == "warehouse"


def test_load_warehouse_snapshots_batch(tmp_path, monkeypatch):
    wh = tmp_path / "warehouse" / "daily" / "2026"
    wh.mkdir(parents=True)
    pd.DataFrame([
        {"symbol": "600519.SH", "date": "2026-06-12", "close": 1300.0, "preclose": 1280.0, "pct_chg": 1.56},
        {"symbol": "000001.SZ", "date": "2026-06-12", "close": 11.0, "preclose": 10.8, "pct_chg": 1.85},
    ]).to_parquet(wh / "06.parquet", index=False)
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))
    snaps = load_warehouse_snapshots(["600519.SH", "000001.SZ", "MISSING.SH"])
    assert snaps["600519.SH"]["price"] == 1300.0
    assert "MISSING.SH" not in snaps
