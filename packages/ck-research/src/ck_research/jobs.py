"""Research async job status files under runtime/research/jobs/."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from ck_contracts.paths import resolve_local_path


def job_path(job_id: str) -> Path:
    return resolve_local_path("research", "jobs", f"{job_id}.json")


def write_job(job: dict[str, Any]) -> Path:
    path = job_path(job["job_id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(job, indent=2), encoding="utf-8")
    return path


def read_job(job_id: str) -> dict[str, Any]:
    path = job_path(job_id)
    if not path.exists():
        raise FileNotFoundError(f"job not found: {job_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def update_job(job_id: str, **fields: Any) -> dict[str, Any]:
    job = read_job(job_id)
    job.update(fields)
    write_job(job)
    return job


def new_job(job_type: str, params: dict[str, Any]) -> dict[str, Any]:
    return {
        "job_id": str(uuid4()),
        "type": job_type,
        "status": "pending",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "params": params,
        "result": None,
        "error": None,
    }
