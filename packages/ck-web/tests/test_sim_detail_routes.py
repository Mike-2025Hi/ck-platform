"""Sim detail API tests."""
import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from ck_web.app import app


@pytest.fixture
def account_env(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    (root / "config" / "sim" / "accounts").mkdir(parents=True)
    (root / "config" / "storage.yaml").write_text("ssd_root: /tmp\n", encoding="utf-8")
    (root / "config" / "sim" / "defaults.yaml").write_text(
        "initial_capital: 100000\nmax_positions: 5\naccuracy:\n  disclaimer: Tencent intraday quotes test\n",
        encoding="utf-8",
    )
    (root / "config" / "sim" / "accounts" / "test_acct.yaml").write_text(
        "account_id: test_acct\nlane_id: trend\nsymbols:\n  - 600519.SH\n  - 000001.SZ\n",
        encoding="utf-8",
    )
    runtime = root / "runtime"
    sim_dir = runtime / "sim" / "test_acct"
    sim_dir.mkdir(parents=True)
    (runtime / "market").mkdir(parents=True)
    (runtime / "scores").mkdir(parents=True)
    (sim_dir / "account.json").write_text(
        json.dumps({
            "account_id": "test_acct",
            "cash": 50000.0,
            "initial_capital": 100000.0,
            "max_positions": 5,
            "positions": {
                "600519.SH": {
                    "symbol": "600519.SH",
                    "shares": 100,
                    "avg_cost": 1400.0,
                    "buy_date": "2026-06-01",
                }
            },
        }),
        encoding="utf-8",
    )
    (sim_dir / "trades.json").write_text(
        json.dumps({
            "account_id": "test_acct",
            "trades": [
                {
                    "time": "2026-06-01T10:00:00",
                    "symbol": "600519.SH",
                    "action": "buy",
                    "shares": 100,
                    "price": 1400.0,
                    "amount": 140000.0,
                    "reason": "signal",
                }
            ],
        }),
        encoding="utf-8",
    )
    (runtime / "market" / "quotes.json").write_text(
        json.dumps({
            "updated_at": "2026-06-14T10:00:00+00:00",
            "quotes": {
                "600519.SH": {
                    "symbol": "600519.SH",
                    "name": "贵州茅台",
                    "price": 1500.0,
                    "change_pct": 2.5,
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
    scores = pd.DataFrame([
        {"date": "2026-06-13", "symbol": "600519.SH", "score": 0.10, "combo_id": "sim"},
        {"date": "2026-06-14", "symbol": "600519.SH", "score": 0.18, "combo_id": "sim"},
        {"date": "2026-06-14", "symbol": "000001.SZ", "score": 0.05, "combo_id": "sim"},
    ])
    scores.to_parquet(runtime / "scores" / "test_acct.parquet", index=False)
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    monkeypatch.setattr("ck_web.readers.project_root", lambda: root)
    return root


def test_account_detail(account_env):
    client = TestClient(app)
    resp = client.get("/api/sim/accounts/test_acct/detail")
    assert resp.status_code == 200
    data = resp.json()
    assert data["cash"] == 50000.0
    assert data["position_count"] == 1
    assert "Tencent intraday quotes" in data["disclaimer"]


def test_account_positions(account_env):
    client = TestClient(app)
    resp = client.get("/api/sim/accounts/test_acct/positions")
    assert resp.status_code == 200
    pos = resp.json()["positions"][0]
    assert pos["symbol"] == "600519.SH"
    assert pos["current_price"] == 1500.0
    assert pos["pnl_pct"] > 0


def test_account_trades(account_env):
    client = TestClient(app)
    resp = client.get("/api/sim/accounts/test_acct/trades")
    assert resp.status_code == 200
    assert resp.json()["trades"][0]["action"] == "buy"


def test_account_watchlist(account_env):
    client = TestClient(app)
    resp = client.get("/api/sim/accounts/test_acct/watchlist")
    assert resp.status_code == 200
    symbols = {item["symbol"] for item in resp.json()["symbols"]}
    assert symbols == {"600519.SH", "000001.SZ"}


def test_account_scores(account_env):
    client = TestClient(app)
    resp = client.get("/api/sim/accounts/test_acct/scores", params={"symbol": "600519.SH"})
    assert resp.status_code == 200
    assert len(resp.json()["scores"]) == 2


def test_account_scores_top(account_env):
    client = TestClient(app)
    resp = client.get("/api/sim/accounts/test_acct/scores/top")
    assert resp.status_code == 200
    assert resp.json()["top"][0]["symbol"] == "600519.SH"


def test_account_scores_changes(account_env):
    client = TestClient(app)
    resp = client.get("/api/sim/accounts/test_acct/scores/changes", params={"threshold": 0.05})
    assert resp.status_code == 200
    changes = resp.json()["changes"]
    assert any(c["symbol"] == "600519.SH" for c in changes)


def test_account_not_found(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    (root / "config").mkdir(parents=True)
    (root / "config" / "storage.yaml").write_text("x: 1\n", encoding="utf-8")
    (root / "config" / "sim").mkdir(parents=True)
    (root / "config" / "sim" / "defaults.yaml").write_text("initial_capital: 1\n", encoding="utf-8")
    monkeypatch.setenv("CK_LOCAL_ROOT", str(root / "runtime"))
    monkeypatch.setattr("ck_web.readers.project_root", lambda: root)
    client = TestClient(app)
    resp = client.get("/api/sim/accounts/missing_acct/detail")
    assert resp.status_code == 404
