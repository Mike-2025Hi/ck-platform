"""runtime/versions.json merge-write bus (watch-market spec §4.3)."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ck_contracts.paths import resolve_local_path


def versions_path() -> Path:
    return resolve_local_path("versions.json")


def file_version(path: Path) -> str:
    raw = path.read_bytes()
    return hashlib.sha256(raw).hexdigest()[:16]


def read_versions() -> dict[str, Any]:
    path = versions_path()
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def bump_version(domain: str, payload: dict[str, Any], *, subkey: str | None = None) -> Path:
    data = read_versions()
    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    if subkey:
        bucket = data.setdefault(domain, {})
        if not isinstance(bucket, dict):
            bucket = {}
            data[domain] = bucket
        bucket[subkey] = payload
    else:
        data[domain] = payload
    target = versions_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    return target
