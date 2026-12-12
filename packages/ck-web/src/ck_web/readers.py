"""Read-only runtime snapshot helpers for ck-web (no ck-market / ck-sim imports)."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from ck_contracts.config_loader import load_yaml
from ck_contracts.paths import resolve_local_path
from fastapi import HTTPException


def project_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "config" / "storage.yaml").exists():
            return parent
    return Path.cwd()


def read_quotes_payload() -> dict:
    path = resolve_local_path("market", "quotes.json")
    if not path.exists():
        return {"updated_at": None, "quotes": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def load_account_config(account_id: str) -> dict:
    root = project_root()
    account_path = root / "config" / "sim" / "accounts" / f"{account_id}.yaml"
    if not account_path.exists():
        raise HTTPException(status_code=404, detail=f"account {account_id} not found")
    defaults = load_yaml(root / "config" / "sim" / "defaults.yaml")
    return {**defaults, **load_yaml(account_path)}


def load_account_state(account_id: str) -> dict:
    path = resolve_local_path("sim", account_id, "account.json")
    if not path.exists():
        return {
            "account_id": account_id,
            "cash": 0.0,
            "initial_capital": 0.0,
            "max_positions": 5,
            "positions": {},
        }
    return json.loads(path.read_text(encoding="utf-8"))


def load_trades(account_id: str) -> list[dict]:
    path = resolve_local_path("sim", account_id, "trades.json")
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8")).get("trades", [])


def scores_file(account_id: str) -> Path:
    ts = resolve_local_path("scores", account_id, "timeseries.parquet")
    if ts.exists():
        return ts
    return resolve_local_path("scores", f"{account_id}.parquet")


def load_scores_df(account_id: str) -> pd.DataFrame:
    path = scores_file(account_id)
    if not path.exists():
        return pd.DataFrame()
    return pd.read_parquet(path)


def _quote_price(quotes: dict, symbol: str, fallback: float = 0.0) -> float:
    q = quotes.get(symbol, {})
    price = float(q.get("price") or 0)
    return price if price > 0 else fallback


def build_positions(account_id: str) -> list[dict]:
    state = load_account_state(account_id)
    quotes = read_quotes_payload().get("quotes", {})
    positions = []
    for sym, pos in state.get("positions", {}).items():
        shares = int(pos.get("shares", 0))
        avg_cost = float(pos.get("avg_cost", 0))
        price = _quote_price(quotes, sym, avg_cost)
        market_value = round(shares * price, 2)
        pnl = round(shares * (price - avg_cost), 2)
        pnl_pct = round((price / avg_cost - 1) * 100, 2) if avg_cost > 0 else 0.0
        q = quotes.get(sym, {})
        positions.append({
            "symbol": sym,
            "name": q.get("name", ""),
            "shares": shares,
            "avg_cost": round(avg_cost, 2),
            "current_price": round(price, 2),
            "change_pct": round(float(q.get("change_pct") or 0), 2),
            "market_value": market_value,
            "pnl": pnl,
            "pnl_pct": pnl_pct,
            "buy_date": pos.get("buy_date", ""),
        })
    return sorted(positions, key=lambda x: x["pnl_pct"], reverse=True)


def build_account_detail(account_id: str) -> dict:
    cfg = load_account_config(account_id)
    state = load_account_state(account_id)
    positions = build_positions(account_id)
    market_value = sum(p["market_value"] for p in positions)
    cash = float(state.get("cash", 0))
    initial = float(state.get("initial_capital", cfg.get("initial_capital", 0)))
    total_asset = round(cash + market_value, 2)
    total_pnl_pct = round((total_asset / initial - 1) * 100, 2) if initial > 0 else 0.0
    disclaimer = cfg.get("accuracy", {}).get("disclaimer", "")
    return {
        "account_id": account_id,
        "lane_id": cfg.get("lane_id"),
        "cash": round(cash, 2),
        "initial_capital": initial,
        "total_asset": total_asset,
        "total_pnl_pct": total_pnl_pct,
        "position_count": len(positions),
        "max_positions": int(state.get("max_positions", cfg.get("max_positions", 5))),
        "disclaimer": disclaimer,
    }


def latest_scores_by_symbol(account_id: str) -> dict[str, float]:
    df = load_scores_df(account_id)
    if df.empty:
        return {}
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    latest_date = df["date"].max()
    sub = df[df["date"] == latest_date]
    return {row["symbol"]: float(row["score"]) for _, row in sub.iterrows()}


def build_watchlist(account_id: str) -> dict:
    cfg = load_account_config(account_id)
    quotes_payload = read_quotes_payload()
    quotes = quotes_payload.get("quotes", {})
    score_map = latest_scores_by_symbol(account_id)
    symbols = cfg.get("symbols") or []
    items = []
    for sym in symbols:
        q = quotes.get(sym, {})
        items.append({
            "symbol": sym,
            "name": q.get("name", ""),
            "price": round(float(q.get("price") or 0), 2),
            "change_pct": round(float(q.get("change_pct") or 0), 2),
            "score": round(score_map.get(sym, 0.0), 4),
            "update_time": q.get("update_time", ""),
        })
    items.sort(key=lambda x: x["change_pct"], reverse=True)
    return {
        "account_id": account_id,
        "updated_at": quotes_payload.get("updated_at"),
        "symbols": items,
    }


def filter_scores(
    account_id: str,
    *,
    symbol: str | None = None,
    start: str | None = None,
    end: str | None = None,
) -> list[dict]:
    df = load_scores_df(account_id)
    if df.empty:
        return []
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    if symbol:
        df = df[df["symbol"] == symbol]
    if start:
        df = df[df["date"] >= pd.Timestamp(start)]
    if end:
        df = df[df["date"] <= pd.Timestamp(end)]
    records = []
    for _, row in df.sort_values(["date", "symbol"]).iterrows():
        records.append({
            "date": row["date"].strftime("%Y-%m-%d"),
            "symbol": row["symbol"],
            "score": round(float(row["score"]), 6),
            "combo_id": row.get("combo_id", ""),
        })
    return records


def top_scores(account_id: str, *, limit: int = 20) -> list[dict]:
    df = load_scores_df(account_id)
    if df.empty:
        return []
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    latest = df["date"].max()
    sub = df[df["date"] == latest].sort_values("score", ascending=False).head(limit)
    return [
        {
            "symbol": row["symbol"],
            "score": round(float(row["score"]), 6),
            "date": latest.strftime("%Y-%m-%d"),
        }
        for _, row in sub.iterrows()
    ]


def score_changes(account_id: str, *, threshold: float = 0.05) -> list[dict]:
    df = load_scores_df(account_id)
    if df.empty:
        return []
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    dates = sorted(df["date"].unique())
    if len(dates) < 2:
        return []
    prev_date, curr_date = dates[-2], dates[-1]
    prev = df[df["date"] == prev_date].set_index("symbol")["score"]
    curr = df[df["date"] == curr_date].set_index("symbol")["score"]
    changes = []
    for sym in curr.index:
        if sym not in prev.index:
            continue
        delta = float(curr[sym] - prev[sym])
        if abs(delta) >= threshold:
            changes.append({
                "symbol": sym,
                "prev_score": round(float(prev[sym]), 6),
                "score": round(float(curr[sym]), 6),
                "delta": round(delta, 6),
                "date": curr_date.strftime("%Y-%m-%d"),
            })
    return sorted(changes, key=lambda x: abs(x["delta"]), reverse=True)


