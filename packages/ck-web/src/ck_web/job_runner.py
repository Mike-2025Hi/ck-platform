"""Background subprocess runner for research CLI jobs (no ck-research imports)."""
from __future__ import annotations

import json
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from ck_contracts.config_loader import load_repo_dotenv
from ck_contracts.paths import resolve_local_path

from ck_web.research_readers import project_root

_RESEARCH_CLI = "ck" + "_research"


def job_path(job_id: str) -> Path:
    return resolve_local_path("research", "jobs", f"{job_id}.json")


def write_job(job: dict[str, Any]) -> None:
    path = job_path(job["job_id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(job, indent=2), encoding="utf-8")


def read_job(job_id: str) -> dict[str, Any] | None:
    path = job_path(job_id)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def create_job(job_type: str, params: dict[str, Any]) -> dict[str, Any]:
    job = {
        "job_id": str(uuid4()),
        "type": job_type,
        "status": "pending",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "params": params,
        "result": None,
        "error": None,
    }
    write_job(job)
    return job


def build_cmd(job_type: str, params: dict[str, Any], *, job_id: str | None = None) -> list[str]:
    root = project_root()
    python = str(root / ".venv" / "bin" / "python")
    if job_type == "enrich_run":
        return [
            python,
            "-m",
            _RESEARCH_CLI,
            "enrich-run",
            "--lane",
            params["lane_id"],
            "--run-id",
            params["run_id"],
        ]
    if job_type == "deep_dive_batch":
        add_factors = params["add_factors"]
        factors_str = (
            ",".join(add_factors) if isinstance(add_factors, list) else str(add_factors)
        )
        return [
            python,
            "-m",
            _RESEARCH_CLI,
            "deep-dive",
            "--lane",
            params["lane_id"],
            "--base-combo-id",
            params["base_combo_id"],
            "--add-factors",
            factors_str,
        ]
    if job_type == "analyze_ic":
        return [
            python,
            "-m",
            _RESEARCH_CLI,
            "analyze",
            "ic",
            "--lane",
            params["lane_id"],
            "--run-id",
            params["run_id"],
            "--combo-id",
            params["combo_id"],
        ]
    if job_type == "analyze_regime_ic":
        return [
            python,
            "-m",
            _RESEARCH_CLI,
            "analyze",
            "regime-ic",
            "--lane",
            params["lane_id"],
            "--run-id",
            params["run_id"],
            "--combo-id",
            params["combo_id"],
        ]
    if job_type == "analyze_marginal":
        return [
            python,
            "-m",
            _RESEARCH_CLI,
            "analyze",
            "marginal",
            "--lane",
            params["lane_id"],
            "--run-id",
            params["run_id"],
            "--combo-id",
            params["combo_id"],
        ]
    if job_type == "llm_advise":
        cmd = [
            python,
            "-m",
            _RESEARCH_CLI,
            "llm",
            "advise",
            "--lane",
            params["lane_id"],
            "--run-id",
            params["run_id"],
            "--combo-id",
            params["combo_id"],
            "--output-id",
            job_id or params["combo_id"],
        ]
        return cmd
    if job_type == "weight_optimize":
        return [
            python,
            "-m",
            _RESEARCH_CLI,
            "optimize",
            "weights",
            "--lane",
            params["lane_id"],
            "--run-id",
            params["run_id"],
            "--combo-id",
            params["combo_id"],
        ]
    raise ValueError(f"unsupported job type: {job_type!r}")


def _run_in_background(job_id: str, cmd: list[str]) -> None:
    load_repo_dotenv()
    job = read_job(job_id)
    if job is None:
        return
    job["status"] = "running"
    write_job(job)

    root = project_root()
    proc = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True)
    job = read_job(job_id)
    if job is None:
        return
    if proc.returncode == 0:
        job["status"] = "done"
        result: dict[str, Any] = {
            "exit_code": 0,
            "stdout_tail": (proc.stdout or "")[-2000:],
        }
        if job.get("type") == "llm_advise":
            advise_path = resolve_local_path(
                "research",
                "llm",
                f"{job['job_id']}.json",
            )
            if advise_path.exists():
                result["advise"] = json.loads(advise_path.read_text(encoding="utf-8"))
        job["result"] = result
        job["error"] = None
    else:
        job["status"] = "failed"
        job["result"] = None
        job["error"] = proc.stderr or f"process exited with code {proc.returncode}"
    write_job(job)


def start_job(job: dict[str, Any]) -> None:
    cmd = build_cmd(job["type"], job["params"], job_id=job["job_id"])
    thread = threading.Thread(
        target=_run_in_background,
        args=(job["job_id"], cmd),
        daemon=True,
    )
    thread.start()
