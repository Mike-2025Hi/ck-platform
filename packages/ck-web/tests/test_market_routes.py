"""Market quotes API tests."""
import json

from fastapi.testclient import TestClient

from ck_web.app import app


def test_market_quotes_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    client = TestClient(app)
    resp = client.get("/api/market/quotes")
    assert resp.status_code == 200
    data = resp.json()
    assert data["quotes"] == {}
    assert "updated_at" in data


def test_market_quotes_returns_payload(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    market_dir = runtime / "market"
    market_dir.mkdir(parents=True)
    payload = {
        "updated_at": "2026-06-14T10:00:00+00:00",
        "quotes": {
            "600519.SH": {
                "symbol": "600519.SH",
                "name": "贵州茅台",
                "price": 1500.0,
                "change_pct": 1.2,
            }
        },
    }
    (market_dir / "quotes.json").write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    client = TestClient(app)
    resp = client.get("/api/market/quotes")
    assert resp.status_code == 200
    assert resp.json()["quotes"]["600519.SH"]["price"] == 1500.0


def test_market_watchlists_merges_config_and_quotes(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    (root / "config").mkdir(parents=True)
    (root / "config" / "storage.yaml").write_text("ssd_root: /tmp\n", encoding="utf-8")
    wl_dir = root / "config" / "market" / "watchlists"
    wl_dir.mkdir(parents=True)
    (wl_dir / "default.yaml").write_text(
        "id: default\nname: 默认自选\nsymbols:\n  - 600519.SH\n",
        encoding="utf-8",
    )
    runtime = root / "runtime"
    market_dir = runtime / "market"
    market_dir.mkdir(parents=True)
    (market_dir / "quotes.json").write_text(
        json.dumps({
            "updated_at": "2026-06-14T10:00:00Z",
            "quotes": {
                "600519.SH": {
                    "symbol": "600519.SH",
                    "name": "贵州茅台",
                    "price": 1500.0,
                    "change_pct": 1.2,
                },
            },
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    monkeypatch.setattr("ck_web.readers.project_root", lambda: root)
    client = TestClient(app)
    resp = client.get("/api/market/watchlists")
    assert resp.status_code == 200
    data = resp.json()
    assert data["symbol_count"] == 1
    sym = data["symbols"][0]
    assert sym["symbol"] == "600519.SH"
    assert sym["price"] == 1500.0
    assert sym["name"] == "贵州茅台"


def _watchlist_test_setup(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    (root / "config").mkdir(parents=True)
    (root / "config" / "storage.yaml").write_text("ssd_root: /tmp\n", encoding="utf-8")
    wl_dir = root / "config" / "market" / "watchlists"
    wl_dir.mkdir(parents=True)
    (wl_dir / "default.yaml").write_text(
        "id: default\nname: 默认自选\nsymbols:\n  - 600519.SH\n",
        encoding="utf-8",
    )
    runtime = root / "runtime"
    market_dir = runtime / "market"
    market_dir.mkdir(parents=True)
    (market_dir / "quotes.json").write_text(
        json.dumps({"updated_at": "2026-06-14T10:00:00Z", "quotes": {}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    monkeypatch.setattr("ck_web.readers.project_root", lambda: root)
    return root, runtime, TestClient(app)


def test_market_watchlist_add_user_symbol(tmp_path, monkeypatch):
    root, runtime, client = _watchlist_test_setup(tmp_path, monkeypatch)
    resp = client.post("/api/market/watchlists/user", json={"symbol": "000001.SZ"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["symbol"] == "000001.SZ"
    assert "000001.SZ" in data["symbols"]

    user_path = runtime / "market" / "watchlists" / "user.json"
    assert user_path.exists()
    user = json.loads(user_path.read_text(encoding="utf-8"))
    assert user["symbols"] == ["000001.SZ"]

    versions_path = runtime / "versions.json"
    assert versions_path.exists()
    versions = json.loads(versions_path.read_text(encoding="utf-8"))
    assert "watchlists" in versions

    resp2 = client.get("/api/market/watchlists")
    symbols = {s["symbol"]: s for s in resp2.json()["symbols"]}
    assert "000001.SZ" in symbols
    assert symbols["000001.SZ"]["removable"] is True
    assert symbols["600519.SH"]["removable"] is False


def test_market_watchlist_remove_user_symbol(tmp_path, monkeypatch):
    root, runtime, client = _watchlist_test_setup(tmp_path, monkeypatch)
    user_dir = runtime / "market" / "watchlists"
    user_dir.mkdir(parents=True, exist_ok=True)
    (user_dir / "user.json").write_text(
        json.dumps({"updated_at": "2026-06-14T09:00:00Z", "symbols": ["000001.SZ", "600036.SH"]}),
        encoding="utf-8",
    )

    resp = client.delete("/api/market/watchlists/user/000001.SZ")
    assert resp.status_code == 200
    assert resp.json()["symbols"] == ["600036.SH"]

    user = json.loads((user_dir / "user.json").read_text(encoding="utf-8"))
    assert user["symbols"] == ["600036.SH"]


def test_market_watchlist_remove_missing_returns_404(tmp_path, monkeypatch):
    _, _, client = _watchlist_test_setup(tmp_path, monkeypatch)
    resp = client.delete("/api/market/watchlists/user/000001.SZ")
    assert resp.status_code == 404


def test_market_watchlist_add_invalid_symbol(tmp_path, monkeypatch):
    _, _, client = _watchlist_test_setup(tmp_path, monkeypatch)
    resp = client.post("/api/market/watchlists/user", json={"symbol": "bad"})
    assert resp.status_code == 400

