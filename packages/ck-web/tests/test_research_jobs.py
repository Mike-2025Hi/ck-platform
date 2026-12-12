"""Research async job API tests."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from ck_contracts.paths import StoragePaths
from fastapi.testclient import TestClient

from ck_web import job_runner
from ck_web.app import app

FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "research_run"
RUN_ID = "2024-06-01T10_00_e2e_final"
LANE_ID = "trend"


@pytest.fixture
def client(monkeypatch, tmp_path):
    local_root = tmp_path / "runtime"

    def _paths() -> StoragePaths:
        return StoragePaths(
            ssd_root=FIXTURE_ROOT,
            local_root=local_root,
            logs_root=FIXTURE_ROOT / "logs",
            warehouse_root=FIXTURE_ROOT / "warehouse",
            backtest_root=FIXTURE_ROOT,
            audit_root=FIXTURE_ROOT / "audit",
        )

    monkeypatch.setattr("ck_web.research_readers.storage_paths", _paths)
    monkeypatch.setenv("CK_LOCAL_ROOT", str(local_root))
    return TestClient(app)


def _sync_run_in_background(job_id: str, cmd: list[str]) -> None:
    job = job_runner.read_job(job_id)
    assert job is not None
    job["status"] = "running"
    job_runner.write_job(job)
    job = job_runner.read_job(job_id)
    assert job is not None
    job["status"] = "done"
    job["result"] = {"exit_code": 0, "mock": True}
    job["error"] = None
    job_runner.write_job(job)


def test_post_job_creates_pending_json_and_poll_returns_done(client, monkeypatch, tmp_path):
    pending_jobs: list[str] = []

    def _deferred_start(job: dict) -> None:
        pending_jobs.append(job["job_id"])

    monkeypatch.setattr(job_runner, "start_job", _deferred_start)

    resp = client.post(
        "/api/research/jobs",
        json={"type": "enrich_run", "lane_id": LANE_ID, "run_id": RUN_ID},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["type"] == "enrich_run"
    assert body["status"] == "pending"
    assert body["params"] == {"lane_id": LANE_ID, "run_id": RUN_ID}
    job_id = body["job_id"]
    assert pending_jobs == [job_id]

    local_root = tmp_path / "runtime"
    job_file = local_root / "research" / "jobs" / f"{job_id}.json"
    assert job_file.exists()
    on_disk = json.loads(job_file.read_text(encoding="utf-8"))
    assert on_disk["status"] == "pending"

    _sync_run_in_background(job_id, [])

    poll = client.get(f"/api/research/jobs/{job_id}")
    assert poll.status_code == 200
    final = poll.json()
    assert final["status"] == "done"
    assert final["result"]["exit_code"] == 0


def test_get_job_not_found(client):
    resp = client.get("/api/research/jobs/missing-job-id")
    assert resp.status_code == 404


def test_post_job_unsupported_type(client):
    resp = client.post("/api/research/jobs", json={"type": "unknown", "lane_id": LANE_ID})
    assert resp.status_code == 400


def test_post_job_missing_params(client):
    resp = client.post("/api/research/jobs", json={"type": "enrich_run", "lane_id": LANE_ID})
    assert resp.status_code == 422


def test_post_analyze_ic_job(client, monkeypatch):
    pending_jobs: list[str] = []

    def _deferred_start(job: dict) -> None:
        pending_jobs.append(job["job_id"])

    monkeypatch.setattr(job_runner, "start_job", _deferred_start)

    resp = client.post(
        "/api/research/jobs",
        json={
            "type": "analyze_ic",
            "lane_id": LANE_ID,
            "run_id": RUN_ID,
            "combo_id": "c1",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["type"] == "analyze_ic"
    assert body["params"] == {
        "lane_id": LANE_ID,
        "run_id": RUN_ID,
        "combo_id": "c1",
    }
    assert pending_jobs == [body["job_id"]]


def test_post_analyze_marginal_job_missing_combo(client):
    resp = client.post(
        "/api/research/jobs",
        json={"type": "analyze_marginal", "lane_id": LANE_ID, "run_id": RUN_ID},
    )
    assert resp.status_code == 422


def test_build_cmd_analyze_ic():
    cmd = job_runner.build_cmd(
        "analyze_ic",
        {"lane_id": "trend", "run_id": "run1", "combo_id": "c1"},
    )
    assert "analyze" in cmd
    assert "ic" in cmd
    assert "--combo-id" in cmd
    assert "c1" in cmd


def test_post_analyze_regime_ic_job(client, monkeypatch):
    pending_jobs: list[str] = []

    def _deferred_start(job: dict) -> None:
        pending_jobs.append(job["job_id"])

    monkeypatch.setattr(job_runner, "start_job", _deferred_start)

    resp = client.post(
        "/api/research/jobs",
        json={
            "type": "analyze_regime_ic",
            "lane_id": LANE_ID,
            "run_id": RUN_ID,
            "combo_id": "c1",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["type"] == "analyze_regime_ic"
    assert body["params"] == {
        "lane_id": LANE_ID,
        "run_id": RUN_ID,
        "combo_id": "c1",
    }
    assert pending_jobs == [body["job_id"]]


def test_build_cmd_analyze_regime_ic():
    cmd = job_runner.build_cmd(
        "analyze_regime_ic",
        {"lane_id": "trend", "run_id": "run1", "combo_id": "c1"},
    )
    assert "analyze" in cmd
    assert "regime-ic" in cmd
    assert "--combo-id" in cmd
    assert "c1" in cmd


def test_build_cmd_analyze_marginal():
    cmd = job_runner.build_cmd(
        "analyze_marginal",
        {"lane_id": "trend", "run_id": "run1", "combo_id": "c1"},
    )
    assert "analyze" in cmd
    assert "marginal" in cmd
    assert "--combo-id" in cmd


def test_post_llm_advise_job(client, monkeypatch):
    pending_jobs: list[str] = []

    def _deferred_start(job: dict) -> None:
        pending_jobs.append(job["job_id"])

    monkeypatch.setattr(job_runner, "start_job", _deferred_start)

    resp = client.post(
        "/api/research/jobs",
        json={
            "type": "llm_advise",
            "lane_id": LANE_ID,
            "run_id": RUN_ID,
            "combo_id": "c1",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["type"] == "llm_advise"
    assert body["params"] == {
        "lane_id": LANE_ID,
        "run_id": RUN_ID,
        "combo_id": "c1",
    }
    assert pending_jobs == [body["job_id"]]


def test_build_cmd_llm_advise():
    cmd = job_runner.build_cmd(
        "llm_advise",
        {"lane_id": "trend", "run_id": "run1", "combo_id": "c1"},
        job_id="job-abc",
    )
    assert "llm" in cmd
    assert "advise" in cmd
    assert "--output-id" in cmd
    assert "job-abc" in cmd


def test_post_weight_optimize_job(client, monkeypatch):
    pending_jobs: list[str] = []

    def _deferred_start(job: dict) -> None:
        pending_jobs.append(job["job_id"])

    monkeypatch.setattr(job_runner, "start_job", _deferred_start)

    resp = client.post(
        "/api/research/jobs",
        json={
            "type": "weight_optimize",
            "lane_id": LANE_ID,
            "run_id": RUN_ID,
            "combo_id": "c2",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["type"] == "weight_optimize"
    assert body["params"] == {
        "lane_id": LANE_ID,
        "run_id": RUN_ID,
        "combo_id": "c2",
    }
    assert pending_jobs == [body["job_id"]]


def test_build_cmd_weight_optimize():
    cmd = job_runner.build_cmd(
        "weight_optimize",
        {"lane_id": "trend", "run_id": "run1", "combo_id": "c2"},
    )
    assert "optimize" in cmd
    assert "weights" in cmd
    assert "--combo-id" in cmd
    assert "c2" in cmd
