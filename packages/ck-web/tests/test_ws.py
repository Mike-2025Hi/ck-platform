"""WebSocket digest tests."""
import json

import pytest
from fastapi.testclient import TestClient

from ck_web.app import app


@pytest.fixture
def ws_env(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    (root / "config").mkdir(parents=True)
    (root / "config" / "storage.yaml").write_text("ssd_root: /tmp\n", encoding="utf-8")
    (root / "config" / "sim" / "accounts").mkdir(parents=True)
    (root / "config" / "sim" / "defaults.yaml").write_text("initial_capital: 1000\n", encoding="utf-8")
    (root / "config" / "sim" / "accounts" / "test_ws.yaml").write_text(
        "account_id: test_ws\nlane_id: trend\nsymbols:\n  - 600519.SH\n",
        encoding="utf-8",
    )
    runtime = root / "runtime"
    runtime.mkdir(parents=True)
    (runtime / "versions.json").write_text(
        json.dumps({
            "quotes": {"version": "q1", "updated_at": "2026-06-14T10:00:00Z"},
            "watchlists": {"version": "w1"},
            "scores": {"test_ws": {"version": "s1", "scored_at": "2026-06-14T10:30:00Z"}},
            "sim": {"test_ws": {"version": "m1"}},
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    monkeypatch.setattr("ck_web.readers.project_root", lambda: root)
    return root


def test_ws_sends_version_digest(ws_env):
    client = TestClient(app)
    with client.websocket_connect("/ws?account_id=test_ws") as ws:
        data = ws.receive_json()
        assert data["account_id"] == "test_ws"
        assert data["quotes_version"] == "q1"
        assert data["watchlists_version"] == "w1"
        assert data["scores_version"] == "s1"
        assert data["sim_version"] == "m1"
        assert data["scored_at"] == "2026-06-14T10:30:00Z"
        assert data["quotes_updated_at"] == "2026-06-14T10:00:00Z"
