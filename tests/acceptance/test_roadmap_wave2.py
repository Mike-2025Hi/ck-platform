"""Wave 2 health acceptance RB4."""
from fastapi.testclient import TestClient

from ck_web.app import app


def test_rb4_health_reports_snapshot_and_quotes_fields(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    (tmp_path / "ssd" / "warehouse").mkdir(parents=True)
    (tmp_path / "ssd" / "warehouse" / "manifest.json").write_text(
        '{"warehouse_snapshot_id":"snap-1"}', encoding="utf-8"
    )
    (tmp_path / "runtime" / "ingest").mkdir(parents=True)
    (tmp_path / "runtime" / "ingest" / "last_refresh.json").write_text(
        '{"status":"success","last_success_date":"2024-06-01"}', encoding="utf-8"
    )
    client = TestClient(app)
    resp = client.get("/api/health")
    body = resp.json()
    assert body["warehouse_snapshot_id"] == "snap-1"
    assert body["last_refresh"]["status"] == "success"
