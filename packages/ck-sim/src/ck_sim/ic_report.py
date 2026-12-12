"""Weekly IC report for sim scores (R-10)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
from ck_contracts.paths import resolve_local_path
from ck_data.warehouse import WarehouseReader
from loguru import logger

from ck_sim.score import scores_path


def ic_report_path(account_id: str) -> Path:
    return resolve_local_path("sim", account_id, "ic_report.json")


def compute_weekly_ic(
    account_id: str,
    *,
    end_date: str | None = None,
    lookback_days: int = 30,
) -> dict:
    scores_file = scores_path(account_id)
    if not scores_file.exists():
        return {"account_id": account_id, "weeks": [], "status": "no_scores"}

    scores = pd.read_parquet(scores_file)
    if scores.empty:
        return {"account_id": account_id, "weeks": [], "status": "empty_scores"}

    end = pd.Timestamp(end_date or datetime.now().strftime("%Y-%m-%d"))
    start = end - timedelta(days=lookback_days)
    scores = scores.copy()
    scores["date"] = pd.to_datetime(scores["date"])
    scores = scores[(scores["date"] >= start) & (scores["date"] <= end)]
    symbols = sorted(scores["symbol"].unique().tolist())

    reader = WarehouseReader()
    prices = reader.load_daily_extended(symbols, str(start.date()), str(end.date()))
    if prices.empty:
        return {"account_id": account_id, "weeks": [], "status": "no_prices"}
    prices = prices.copy()
    prices["date"] = pd.to_datetime(prices["date"])
    prices = prices.sort_values(["symbol", "date"])
    prices["fwd_ret"] = prices.groupby("symbol")["close"].pct_change().shift(-1)

    merged = scores.merge(
        prices[["date", "symbol", "fwd_ret"]],
        on=["date", "symbol"],
        how="inner",
    )
    if merged.empty:
        return {"account_id": account_id, "weeks": [], "status": "no_overlap"}

    merged["week"] = merged["date"].dt.to_period("W").astype(str)
    weeks = []
    for week, group in merged.groupby("week"):
        if len(group) < 5:
            continue
        ic = group["score"].corr(group["fwd_ret"])
        weeks.append({"week": week, "ic": round(float(ic), 4), "n": int(len(group))})

    payload = {
        "account_id": account_id,
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "weeks": weeks,
        "status": "ok",
    }
    logger.info(f"IC report {account_id}: {len(weeks)} weeks")
    return payload


def write_ic_report(account_id: str, payload: dict | None = None) -> Path:
    payload = payload or compute_weekly_ic(account_id)
    path = ic_report_path(account_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
