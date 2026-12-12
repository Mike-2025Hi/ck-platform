"""Rankings API tests."""
import json

import pytest
from fastapi.testclient import TestClient

from ck_web.app import app


@pytest.fixture
def rankings_env(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    (root / "config").mkdir(parents=True)
    (root / "config" / "storage.yaml").write_text("ssd_root: /tmp\n", encoding="utf-8")
    runtime = root / "runtime"
    scores_dir = runtime / "scores" / "trend_main"
    scores_dir.mkdir(parents=True)
    (runtime / "market").mkdir(parents=True)
    (scores_dir / "rankings.json").write_text(
        json.dumps({
            "account_id": "trend_main",
            "combo_id": "tier1-aroon-oos",
            "scored_at": "2026-06-14T10:30:00Z",
            "universe_size": 100,
            "top_n": 2,
            "items": [
                {"rank": 1, "symbol": "600519.SH", "score": 92.5, "raw_score": 41.2},
                {"rank": 2, "symbol": "000001.SZ", "score": 71.0, "raw_score": 28.4},
            ],
        }),
        encoding="utf-8",
    )
    (scores_dir / "meta.json").write_text(
        json.dumps({
            "account_id": "trend_main",
            "combo_id": "tier1-aroon-oos",
            "scored_at": "2026-06-14T10:30:00Z",
            "universe_size": 100,
            "interval_min": 30,
            "universe_mode": "liquidity_top",
        }),
        encoding="utf-8",
    )
    (runtime / "market" / "quotes.json").write_text(
        json.dumps({
            "updated_at": "2026-06-14T10:30:00Z",
            "quotes": {
                "600519.SH": {
                    "symbol": "600519.SH",
                    "name": "贵州茅台",
                    "price": 1500.0,
                    "change_pct": 1.2,
                },
                "000001.SZ": {
                    "symbol": "000001.SZ",
                    "name": "平安银行",
                    "price": 12.5,
                    "change_pct": -0.5,
                },
            },
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    return root


def test_rankings_merges_quotes(rankings_env):
    client = TestClient(app)
    resp = client.get("/api/sim/accounts/trend_main/rankings")
    assert resp.status_code == 200
    data = resp.json()
    assert data["combo_id"] == "tier1-aroon-oos"
    item = data["items"][0]
    assert item["price"] == 1500.0
    assert item["change_pct"] == 1.2
    assert item["name"] == "贵州茅台"
    assert 0 <= item["score"] <= 100


def test_rankings_meta(rankings_env):
    client = TestClient(app)
    resp = client.get("/api/sim/accounts/trend_main/rankings/meta")
    assert resp.status_code == 200
    meta = resp.json()
    assert meta["universe_size"] == 100
    assert meta["combo_id"] == "tier1-aroon-oos"


def test_rankings_not_found(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    client = TestClient(app)
    resp = client.get("/api/sim/accounts/missing/rankings")
    assert resp.status_code == 404
