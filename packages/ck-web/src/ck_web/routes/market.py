from __future__ import annotations

from ck_web.kline import build_kline
from ck_web.readers import read_quotes_payload
from ck_web.watchlists import add_user_symbol, load_market_watchlists, remove_user_symbol
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter(prefix="/api/market", tags=["market"])


class WatchlistSymbolBody(BaseModel):
    symbol: str


@router.get("/quotes")
def get_quotes() -> dict:
    return read_quotes_payload()


@router.get("/watchlists")
def market_watchlists(account_id: str | None = None) -> dict:
    return load_market_watchlists(account_id=account_id)


@router.post("/watchlists/user")
def market_watchlist_add(body: WatchlistSymbolBody) -> dict:
    return add_user_symbol(body.symbol)


@router.delete("/watchlists/user/{symbol}")
def market_watchlist_remove(symbol: str) -> dict:
    return remove_user_symbol(symbol)


@router.get("/kline/{symbol}")
def market_kline(symbol: str, freq: str = "d", days: int = 240) -> dict:
    payload = build_kline(symbol, freq=freq, days=days)
    if payload.get("error") and not payload.get("data"):
        raise HTTPException(status_code=404, detail=payload["error"])
    return payload
