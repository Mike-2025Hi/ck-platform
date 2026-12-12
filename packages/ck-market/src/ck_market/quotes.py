"""Atomic quotes.json writer."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ck_contracts.paths import resolve_local_path
from ck_contracts.versions import bump_version, file_version

from ck_market.providers.tencent import Quote, fetch_quotes


def quotes_path() -> Path:
    return resolve_local_path("market", "quotes.json")


def write_quotes(quotes: dict[str, Quote], *, path: Path | None = None) -> Path:
    target = path or quotes_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    merged = {sym: q.to_dict() for sym, q in quotes.items()}
    updated_at = datetime.now(timezone.utc).isoformat()
    payload = {
        "updated_at": updated_at,
        "quotes": merged,
        "symbol_count": len(merged),
    }
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    return target


def read_quotes(path: Path | None = None) -> dict:
    target = path or quotes_path()
    if not target.exists():
        return {"quotes": {}}
    return json.loads(target.read_text(encoding="utf-8"))


def merge_refresh_quotes(symbols: list[str], *, path: Path | None = None) -> Path:
    target = path or quotes_path()
    existing = read_quotes(path=target)
    fetched = fetch_quotes(symbols)
    merged_quotes = dict(existing.get("quotes", {}))
    for sym, quote in fetched.items():
        merged_quotes[sym] = quote.to_dict()
    updated_at = datetime.now(timezone.utc).isoformat()
    payload = {
        "updated_at": updated_at,
        "quotes": merged_quotes,
        "symbol_count": len(merged_quotes),
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    bump_version(
        "quotes",
        {
            "version": file_version(target),
            "updated_at": updated_at,
            "symbol_count": len(merged_quotes),
        },
    )
    return target


def refresh_quotes(symbols: list[str]) -> Path:
    return merge_refresh_quotes(symbols)
