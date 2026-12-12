from __future__ import annotations

from ck_web.rankings import load_rankings, load_rankings_meta
from ck_web.readers import (
    build_account_detail,
    build_positions,
    build_watchlist,
    filter_scores,
    load_trades,
    score_changes,
    top_scores,
)
from fastapi import APIRouter

router = APIRouter(prefix="/api/sim/accounts", tags=["sim"])


@router.get("/{account_id}/detail")
def account_detail(account_id: str) -> dict:
    return build_account_detail(account_id)


@router.get("/{account_id}/positions")
def account_positions(account_id: str) -> dict:
    return {"account_id": account_id, "positions": build_positions(account_id)}


@router.get("/{account_id}/trades")
def account_trades(account_id: str) -> dict:
    trades = load_trades(account_id)
    return {"account_id": account_id, "trades": trades[:50]}


@router.get("/{account_id}/watchlist")
def account_watchlist(account_id: str) -> dict:
    return build_watchlist(account_id)


@router.get("/{account_id}/rankings")
def account_rankings(account_id: str) -> dict:
    return load_rankings(account_id)


@router.get("/{account_id}/rankings/meta")
def account_rankings_meta(account_id: str) -> dict:
    return load_rankings_meta(account_id)


@router.get("/{account_id}/scores")
def account_scores(
    account_id: str,
    symbol: str | None = None,
    start: str | None = None,
    end: str | None = None,
) -> dict:
    return {
        "account_id": account_id,
        "symbol": symbol,
        "scores": filter_scores(account_id, symbol=symbol, start=start, end=end),
    }


@router.get("/{account_id}/scores/top")
def account_scores_top(account_id: str, limit: int = 20) -> dict:
    return {"account_id": account_id, "top": top_scores(account_id, limit=limit)}


@router.get("/{account_id}/scores/changes")
def account_scores_changes(account_id: str, threshold: float = 0.05) -> dict:
    return {
        "account_id": account_id,
        "changes": score_changes(account_id, threshold=threshold),
    }
