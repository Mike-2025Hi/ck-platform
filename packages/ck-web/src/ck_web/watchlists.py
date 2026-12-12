"""Merge config watchlists + user.json; enrich with quotes and scores."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from ck_contracts.config_loader import load_yaml
from ck_contracts.paths import resolve_local_path
from ck_contracts.versions import bump_version, file_version
from ck_web import readers
from ck_web.warehouse_quote import load_warehouse_snapshots, merge_quote_fields
from fastapi import HTTPException

_SYMBOL_RE = re.compile(r"^\d{6}\.(SH|SZ)$")


def _config_watchlists_dir() -> Path:
    return readers.project_root() / "config" / "market" / "watchlists"


def _user_watchlist_path() -> Path:
    return resolve_local_path("market", "watchlists", "user.json")


def _load_config_lists() -> list[dict]:
    wl_dir = _config_watchlists_dir()
    if not wl_dir.exists():
        return []
    lists: list[dict] = []
    for yaml_file in sorted(wl_dir.glob("*.yaml")):
        data = load_yaml(yaml_file)
        lists.append({
            "id": data.get("id", yaml_file.stem),
            "name": data.get("name", yaml_file.stem),
            "source": "config",
            "symbols": [str(s) for s in data.get("symbols", [])],
        })
    return lists


def _load_user_list() -> dict:
    path = _user_watchlist_path()
    if not path.exists():
        return {"updated_at": None, "symbols": []}
    return json.loads(path.read_text(encoding="utf-8"))


def _config_symbol_set() -> set[str]:
    symbols: set[str] = set()
    for wl in _load_config_lists():
        symbols.update(wl["symbols"])
    return symbols


def _validate_symbol(symbol: str) -> str:
    sym = symbol.strip().upper()
    if not _SYMBOL_RE.match(sym):
        raise HTTPException(status_code=400, detail=f"invalid symbol: {symbol}")
    return sym


def _write_user_watchlist(symbols: list[str]) -> Path:
    path = _user_watchlist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    updated_at = datetime.now(timezone.utc).isoformat()
    payload = {"updated_at": updated_at, "symbols": symbols}
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    bump_version(
        "watchlists",
        {
            "version": file_version(path),
            "updated_at": updated_at,
            "symbol_count": len(symbols),
        },
    )
    return path


def add_user_symbol(symbol: str) -> dict:
    sym = _validate_symbol(symbol)
    user = _load_user_list()
    symbols = sorted(set(user.get("symbols", [])) | {sym})
    _write_user_watchlist(symbols)
    return {"symbol": sym, "symbols": symbols}


def remove_user_symbol(symbol: str) -> dict:
    sym = _validate_symbol(symbol)
    user = _load_user_list()
    user_set = set(user.get("symbols", []))
    if sym not in user_set:
        raise HTTPException(status_code=404, detail=f"symbol not in user watchlist: {sym}")
    symbols = sorted(user_set - {sym})
    _write_user_watchlist(symbols)
    return {"symbol": sym, "symbols": symbols}


def _score_map_from_latest(account_id: str) -> dict[str, float]:
    path = resolve_local_path("scores", account_id, "latest.parquet")
    if not path.exists():
        return {}
    try:
        df = pd.read_parquet(path)
    except Exception:
        return {}
    if df.empty or "symbol" not in df.columns or "score" not in df.columns:
        return {}
    return {str(row["symbol"]): float(row["score"]) for _, row in df.iterrows()}


def _score_map_from_rankings(account_id: str) -> dict[str, float]:
    path = resolve_local_path("scores", account_id, "rankings.json")
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return {item["symbol"]: float(item["score"]) for item in data.get("items", [])}


def _resolve_scores(account_id: str | None) -> dict[str, float]:
    if not account_id:
        return {}
    scores = _score_map_from_latest(account_id)
    if scores:
        return scores
    return _score_map_from_rankings(account_id)


def load_market_watchlists(*, account_id: str | None = None) -> dict:
    config_lists = _load_config_lists()
    user = _load_user_list()
    user_symbols = [str(s) for s in user.get("symbols", [])]

    lists: list[dict] = list(config_lists)
    if user_symbols:
        lists.append({
            "id": "user",
            "name": "个人自选",
            "source": "user",
            "symbols": user_symbols,
        })

    all_symbols: list[str] = []
    seen: set[str] = set()
    for wl in lists:
        for sym in wl["symbols"]:
            if sym not in seen:
                seen.add(sym)
                all_symbols.append(sym)

    quotes_payload = readers.read_quotes_payload()
    quotes = quotes_payload.get("quotes", {})
    score_map = _resolve_scores(account_id)
    warehouse = load_warehouse_snapshots(all_symbols)

    config_symbols = _config_symbol_set()
    user_symbol_set = set(user_symbols)

    items = []
    for sym in all_symbols:
        fields = merge_quote_fields(sym, quotes=quotes, warehouse=warehouse)
        score = score_map.get(sym)
        items.append({
            "symbol": sym,
            "name": fields["name"],
            "price": fields["price"],
            "change_pct": fields["change_pct"],
            "price_source": fields["price_source"],
            "score": round(score, 4) if score is not None else None,
            "update_time": fields["update_time"],
            "in_config": sym in config_symbols,
            "in_user": sym in user_symbol_set,
            "removable": sym in user_symbol_set,
        })

    return {
        "account_id": account_id,
        "updated_at": user.get("updated_at") or quotes_payload.get("updated_at"),
        "lists": lists,
        "symbols": items,
        "symbol_count": len(items),
    }
