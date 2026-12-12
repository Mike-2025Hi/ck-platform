from __future__ import annotations

import asyncio

from ck_web.readers import load_account_config
from ck_web.versions import build_digest
from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

router = APIRouter(tags=["ws"])

PUSH_INTERVAL_SEC = 3.0


@router.websocket("/ws")
async def ws_digest(ws: WebSocket, account_id: str = "trend_main") -> None:
    try:
        load_account_config(account_id)
    except HTTPException:
        await ws.close(code=4404)
        return
    await ws.accept()
    try:
        while True:
            await ws.send_json(build_digest(account_id))
            await asyncio.sleep(PUSH_INTERVAL_SEC)
    except WebSocketDisconnect:
        return
