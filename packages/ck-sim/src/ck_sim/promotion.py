"""Promotion audit trail (R-24)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ck_contracts.paths import resolve_local_path


def promotions_path() -> Path:
    return resolve_local_path("audit", "promotions.json")


def record_promotion(
    *,
    combo_id: str,
    lane_id: str,
    run_id: str,
    audit_report_path: str,
    promoted_by: str = "system",
    account_id: str | None = None,
    note: str | None = None,
) -> dict:
    path = promotions_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = {"promotions": []}
    entry = {
        "combo_id": combo_id,
        "lane_id": lane_id,
        "run_id": run_id,
        "audit_report_path": audit_report_path,
        "promoted_at": datetime.now(timezone.utc).isoformat(),
        "promoted_by": promoted_by,
    }
    if account_id:
        entry["account_id"] = account_id
    if note:
        entry["note"] = note
    data.setdefault("promotions", []).append(entry)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return entry


def load_promotions() -> dict:
    path = promotions_path()
    if not path.exists():
        return {"promotions": []}
    return json.loads(path.read_text(encoding="utf-8"))
