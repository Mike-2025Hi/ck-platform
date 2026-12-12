"""Quotes snapshot freshness checks for sim execution."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ck_contracts.paths import resolve_local_path
from ck_contracts.session import is_session_open


def quotes_path() -> Path:
    return resolve_local_path("market", "quotes.json")


def load_quotes_payload(path: Path | None = None) -> dict:
    target = path or quotes_path()
    if not target.exists():
        return {}
    return json.loads(target.read_text(encoding="utf-8"))


def parse_quotes_updated_at(payload: dict) -> datetime | None:
    raw = payload.get("updated_at")
    if not raw:
        return None
    text = str(raw).replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _now_utc(now: datetime) -> datetime:
    if now.tzinfo is None:
        local_tz = datetime.now().astimezone().tzinfo or timezone.utc
        return now.replace(tzinfo=local_tz).astimezone(timezone.utc)
    return now.astimezone(timezone.utc)


def is_quotes_fresh(
    payload: dict,
    *,
    now: datetime | None = None,
    max_age_sec: int = 120,
    require_today: bool = True,
) -> tuple[bool, str]:
    """Return (fresh, reason). Never raises."""
    ref = now or datetime.now()
    quotes = payload.get("quotes") or {}
    if not quotes:
        return False, "empty quotes"

    updated = parse_quotes_updated_at(payload)
    if updated is None:
        return False, "missing updated_at"

    age_sec = (_now_utc(ref) - updated.astimezone(timezone.utc)).total_seconds()
    if age_sec > max_age_sec:
        return False, f"age {int(age_sec)}s > {max_age_sec}s"

    if require_today and is_session_open(ref):
        updated_local = updated.astimezone().date()
        if updated_local != ref.date():
            return False, "updated_at not today"

    return True, ""


def is_quotes_file_fresh(
    *,
    path: Path | None = None,
    now: datetime | None = None,
    max_age_sec: int = 120,
    require_today: bool = True,
) -> tuple[bool, str]:
    payload = load_quotes_payload(path)
    if not payload:
        return False, "quotes file missing or empty"
    return is_quotes_fresh(
        payload,
        now=now,
        max_age_sec=max_age_sec,
        require_today=require_today,
    )
