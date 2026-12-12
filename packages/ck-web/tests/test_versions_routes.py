"""Versions API tests."""
import json

from fastapi.testclient import TestClient

from ck_web.app import app
from ck_web.versions import build_digest


def test_get_versions(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir(parents=True)
    payload = {
        "updated_at": "2026-06-14T10:30:05Z",
        "quotes": {"version": "q1", "updated_at": "2026-06-14T10:30:00Z"},
        "watchlists": {"version": "w1"},
        "scores": {"trend_main": {"version": "s1", "scored_at": "2026-06-14T10:30:00Z"}},
        "sim": {"trend_main": {"version": "m1"}},
    }
    (runtime / "versions.json").write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    client = TestClient(app)
    resp = client.get("/api/versions")
    assert resp.status_code == 200
    assert resp.json()["quotes"]["version"] == "q1"


def test_build_digest(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir(parents=True)
    payload = {
        "quotes": {"version": "q1", "updated_at": "2026-06-14T10:30:00Z"},
        "watchlists": {"version": "w1"},
        "scores": {"trend_main": {"version": "s1", "scored_at": "2026-06-14T10:30:00Z"}},
        "sim": {"trend_main": {"version": "m1"}},
    }
    (runtime / "versions.json").write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    digest = build_digest("trend_main")
    assert digest["quotes_version"] == "q1"
    assert digest["watchlists_version"] == "w1"
    assert digest["scores_version"] == "s1"
    assert digest["sim_version"] == "m1"
    assert digest["scored_at"] == "2026-06-14T10:30:00Z"
    assert digest["quotes_updated_at"] == "2026-06-14T10:30:00Z"
