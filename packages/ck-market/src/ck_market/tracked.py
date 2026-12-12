"""Resolve tracked feed universe (watch-market spec §3.2)."""
from __future__ import annotations

import json
from pathlib import Path

from ck_contracts.config_loader import load_yaml
from ck_contracts.paths import resolve_local_path

from ck_market.watchlist import load_config_watchlist_symbols, load_user_watchlist_symbols


def _project_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "config" / "storage.yaml").exists():
            return parent
    return Path.cwd()


def load_rankings_symbols(*, max_per_account: int = 800) -> list[str]:
    scores_root = resolve_local_path("scores")
    symbols: set[str] = set()
    if not scores_root.exists():
        return []
    for rankings_path in sorted(scores_root.glob("*/rankings.json")):
        try:
            data = json.loads(rankings_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for item in data.get("items", [])[:max_per_account]:
            if sym := item.get("symbol"):
                symbols.add(str(sym))
    return sorted(symbols)


def load_latest_score_symbols(*, max_per_account: int = 800) -> list[str]:
    scores_root = resolve_local_path("scores")
    symbols: set[str] = set()
    if not scores_root.exists():
        return []
    for latest_path in sorted(scores_root.glob("*/latest.parquet")):
        try:
            import pandas as pd

            df = pd.read_parquet(latest_path, columns=["symbol"])
        except Exception:
            continue
        for sym in df["symbol"].astype(str).head(max_per_account):
            symbols.add(sym)
    return sorted(symbols)


def load_sim_position_symbols() -> list[str]:
    sim_root = resolve_local_path("sim")
    symbols: set[str] = set()
    if not sim_root.exists():
        return []
    for account_path in sorted(sim_root.glob("*/account.json")):
        try:
            data = json.loads(account_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        symbols.update(data.get("positions", {}).keys())
    return sorted(symbols)


def load_account_config_symbols() -> list[str]:
    accounts_dir = _project_root() / "config" / "sim" / "accounts"
    if not accounts_dir.exists():
        return []
    symbols: set[str] = set()
    for yaml_file in sorted(accounts_dir.glob("*.yaml")):
        cfg = load_yaml(yaml_file)
        uni = cfg.get("universe") or {}
        mode = uni.get("mode")
        if mode == "symbols":
            symbols.update(uni.get("symbols") or cfg.get("symbols") or [])
        elif mode == "liquidity_top":
            account_id = cfg.get("account_id", yaml_file.stem)
            rankings_path = resolve_local_path("scores", account_id, "rankings.json")
            if rankings_path.exists():
                try:
                    data = json.loads(rankings_path.read_text(encoding="utf-8"))
                    for item in data.get("items", []):
                        if sym := item.get("symbol"):
                            symbols.add(str(sym))
                except (OSError, json.JSONDecodeError):
                    pass
            latest_path = resolve_local_path("scores", account_id, "latest.parquet")
            if latest_path.exists():
                try:
                    import pandas as pd

                    df = pd.read_parquet(latest_path, columns=["symbol"])
                    symbols.update(df["symbol"].astype(str).tolist())
                except Exception:
                    pass
        elif syms := cfg.get("symbols"):
            symbols.update(syms)
    return sorted(symbols)


def resolve_tracked_symbols() -> list[str]:
    symbols: set[str] = set()
    symbols |= set(load_config_watchlist_symbols())
    symbols |= set(load_user_watchlist_symbols())
    symbols |= set(load_rankings_symbols())
    symbols |= set(load_latest_score_symbols())
    symbols |= set(load_account_config_symbols())
    symbols |= set(load_sim_position_symbols())
    return sorted(symbols)
