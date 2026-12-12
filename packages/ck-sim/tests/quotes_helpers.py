"""Shared quotes.json fixtures for ck-sim tests."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


def write_fresh_quotes(
    runtime: Path,
    symbols: list[str],
    *,
    price: float = 10.0,
    updated_at: str | None = None,
) -> None:
    quotes = {
        sym: {
            "symbol": sym,
            "price": price,
            "bid1": price - 0.1,
            "ask1": price + 0.1,
            "bid1_vol": 10000,
            "ask1_vol": 10000,
        }
        for sym in symbols
    }
    ts = updated_at or datetime.now(timezone.utc).isoformat()
    market_dir = runtime / "market"
    market_dir.mkdir(parents=True, exist_ok=True)
    market_dir.joinpath("quotes.json").write_text(
        json.dumps({"updated_at": ts, "quotes": quotes}),
        encoding="utf-8",
    )


def utc_on_local_day(local_dt: datetime) -> str:
    """Build a fresh UTC updated_at on the same calendar day as naive local_dt."""
    local_tz = datetime.now().astimezone().tzinfo or timezone.utc
    local_aware = local_dt.replace(tzinfo=local_tz)
    return local_aware.astimezone(timezone.utc).isoformat()
