"""Market feed loop."""
from __future__ import annotations

import time
from pathlib import Path

from ck_contracts.config_loader import load_yaml
from ck_contracts.logging import setup_service_logging
from ck_contracts.session import is_session_open, session_should_exit
from loguru import logger

from ck_market.quotes import merge_refresh_quotes
from ck_market.tracked import resolve_tracked_symbols


def _project_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "config" / "storage.yaml").exists():
            return parent
    return Path.cwd()


def _resolve_feed_symbols(cfg: dict) -> list[str]:
    universe = cfg.get("universe", {})
    if isinstance(universe, dict) and universe.get("mode") == "tracked":
        return resolve_tracked_symbols()
    if symbols := cfg.get("symbols"):
        return list(symbols)
    return ["600519.SH", "000001.SZ"]


def run_feed(*, once: bool = False) -> int:
    setup_service_logging("market")
    cfg = load_yaml(_project_root() / "config" / "market" / "feed.yaml")
    symbols = _resolve_feed_symbols(cfg)
    interval = int(cfg.get("interval_sec", 5))
    respect_session = bool(cfg.get("respect_session", True))

    while True:
        if session_should_exit():
            logger.info("market feed session end (>= 15:05)")
            return 0
        if not respect_session or is_session_open():
            path = merge_refresh_quotes(symbols)
            logger.info(f"quotes refreshed: {len(symbols)} symbols -> {path}")
        else:
            logger.debug("outside session window; skipping fetch")
        if once:
            return 0
        symbols = _resolve_feed_symbols(cfg)
        time.sleep(interval)
