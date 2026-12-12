"""Read precomputed strategy rankings and merge quotes (watch-market spec §4.2)."""
from __future__ import annotations

import json

from ck_contracts.paths import resolve_local_path
from ck_web.readers import read_quotes_payload
from ck_web.warehouse_quote import load_warehouse_snapshots, merge_quote_fields
from fastapi import HTTPException


def load_rankings(account_id: str) -> dict:
    path = resolve_local_path("scores", account_id, "rankings.json")
    if not path.exists():
        raise HTTPException(status_code=404, detail="rankings not found")
    data = json.loads(path.read_text(encoding="utf-8"))
    quotes = read_quotes_payload().get("quotes", {})
    symbols = [item["symbol"] for item in data.get("items", [])]
    warehouse = load_warehouse_snapshots(symbols)
    for item in data.get("items", []):
        fields = merge_quote_fields(item["symbol"], quotes=quotes, warehouse=warehouse)
        item.update(fields)
    return data


def load_rankings_meta(account_id: str) -> dict:
    path = resolve_local_path("scores", account_id, "meta.json")
    if not path.exists():
        raise HTTPException(status_code=404, detail="rankings meta not found")
    return json.loads(path.read_text(encoding="utf-8"))
