"""Config and user watchlist load/save (watch-market spec §3.3)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ck_contracts.config_loader import load_yaml
from ck_contracts.paths import resolve_local_path
from ck_contracts.versions import bump_version, file_version


def _project_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "config" / "storage.yaml").exists():
            return parent
    return Path.cwd()


def config_watchlists_dir() -> Path:
    return _project_root() / "config" / "market" / "watchlists"


def user_watchlist_path() -> Path:
    return resolve_local_path("market", "watchlists", "user.json")


def load_config_watchlist_symbols() -> list[str]:
    symbols: set[str] = set()
    wl_dir = config_watchlists_dir()
    if not wl_dir.exists():
        return []
    for yaml_file in sorted(wl_dir.glob("*.yaml")):
        data = load_yaml(yaml_file)
        for sym in data.get("symbols", []):
            symbols.add(str(sym))
    return sorted(symbols)


def load_user_watchlist() -> dict:
    path = user_watchlist_path()
    if not path.exists():
        return {"symbols": []}
    return json.loads(path.read_text(encoding="utf-8"))


def load_user_watchlist_symbols() -> list[str]:
    return list(load_user_watchlist().get("symbols", []))


def write_user_watchlist(symbols: list[str]) -> Path:
    path = user_watchlist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    updated_at = datetime.now(timezone.utc).isoformat()
    payload = {"updated_at": updated_at, "symbols": symbols}
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


def _bump_watchlists_version(path: Path, symbol_count: int) -> None:
    updated_at = datetime.now(timezone.utc).isoformat()
    bump_version(
        "watchlists",
        {
            "version": file_version(path),
            "updated_at": updated_at,
            "symbol_count": symbol_count,
        },
    )


def add_symbol(symbol: str) -> None:
    symbols = sorted(set(load_user_watchlist().get("symbols", [])) | {symbol})
    path = write_user_watchlist(symbols)
    _bump_watchlists_version(path, len(symbols))


def remove_symbol(symbol: str) -> None:
    symbols = sorted(set(load_user_watchlist().get("symbols", [])) - {symbol})
    path = write_user_watchlist(symbols)
    _bump_watchlists_version(path, len(symbols))


def list_symbols() -> list[str]:
    return load_user_watchlist_symbols()
