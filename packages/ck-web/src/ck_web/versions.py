"""Read runtime versions.json and build WS digest (watch-market spec §7.1)."""
from __future__ import annotations

from typing import Any

from ck_contracts.versions import read_versions as _read_versions


def read_versions() -> dict[str, Any]:
    return _read_versions()


def build_digest(account_id: str) -> dict[str, Any]:
    v = read_versions()
    scores = v.get("scores", {}).get(account_id, {})
    sim = v.get("sim", {}).get(account_id, {})
    quotes = v.get("quotes", {})
    watchlists = v.get("watchlists", {})
    return {
        "account_id": account_id,
        "quotes_version": quotes.get("version"),
        "watchlists_version": watchlists.get("version"),
        "scores_version": scores.get("version"),
        "sim_version": sim.get("version"),
        "scored_at": scores.get("scored_at"),
        "quotes_updated_at": quotes.get("updated_at"),
    }
