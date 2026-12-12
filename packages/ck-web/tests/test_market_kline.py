"""K-line API tests."""
import pandas as pd
from fastapi.testclient import TestClient

from ck_web.app import app


def test_kline_from_warehouse(tmp_path, monkeypatch):
    wh = tmp_path / "warehouse"
    (wh / "daily" / "2026").mkdir(parents=True)
    rows = []
    for i in range(10):
        rows.append({
            "symbol": "600519.SH",
            "date": f"2026-06-{i+1:02d}",
            "open": 100 + i,
            "high": 105 + i,
            "low": 99 + i,
            "close": 102 + i,
            "volume": 1000 + i,
        })
    pd.DataFrame(rows).to_parquet(wh / "daily" / "2026" / "06.parquet", index=False)
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))

    client = TestClient(app)
    resp = client.get("/api/market/kline/600519.SH", params={"freq": "d", "days": 5})
    assert resp.status_code == 200
    data = resp.json()
    assert data["symbol"] == "600519.SH"
    assert len(data["data"]) == 5


def test_kline_not_found(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    client = TestClient(app)
    resp = client.get("/api/market/kline/999999.SH")
    assert resp.status_code == 404
