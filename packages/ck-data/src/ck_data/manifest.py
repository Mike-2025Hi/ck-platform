"""Warehouse manifest helpers (R-01)."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ck_contracts.paths import StoragePaths

SCHEMA_VERSION = "1"


def new_ingest_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]


def append_manifest_record(
    paths: StoragePaths,
    *,
    ingest_id: str,
    run_type: str,
    domain_row_counts: dict[str, int],
    status: str = "success",
) -> Path:
    manifest_path = paths.warehouse_root / "manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    if manifest_path.exists():
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        data = {"schema_version": SCHEMA_VERSION, "records": []}

    record: dict[str, Any] = {
        "ingest_id": ingest_id,
        "warehouse_snapshot_id": ingest_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "type": run_type,
        "status": status,
        "schema_version": SCHEMA_VERSION,
        "domain_row_counts": domain_row_counts,
    }
    data["schema_version"] = SCHEMA_VERSION
    data["latest_ingest_id"] = ingest_id
    data["warehouse_snapshot_id"] = ingest_id
    data.setdefault("records", []).append(record)
    data["records"] = data["records"][-100:]

    manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest_path


def read_manifest(paths: StoragePaths) -> dict[str, Any]:
    manifest_path = paths.warehouse_root / "manifest.json"
    if not manifest_path.exists():
        return {}
    return json.loads(manifest_path.read_text(encoding="utf-8"))
