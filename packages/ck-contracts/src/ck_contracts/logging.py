from __future__ import annotations

import os
import sys
from datetime import datetime
from typing import Any

from loguru import logger

from ck_contracts.paths import resolve_logs_path

_CONFIGURED: set[str] = set()


def setup_service_logging(
    service: str,
    *,
    lane_id: str | None = None,
    account_id: str | None = None,
    level: str = "INFO",
    max_file_mb: int = 500,
) -> Any:
    """Configure loguru to write under ${SSD}/logs/{service}/ with size rotation.

    If the SSD log path is unavailable, log to stderr only — never raise.
    """
    key = f"{service}:{lane_id}:{account_id}"
    log_dir = resolve_logs_path(service, lane_id=lane_id, account_id=account_id)

    if key not in _CONFIGURED:
        logger.remove()
        _CONFIGURED.add(key)

    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        log_file = log_dir / f"{ts}_{os.getpid()}.log"
        logger.add(
            log_file,
            level=level,
            enqueue=True,
            rotation=f"{max_file_mb} MB",
            encoding="utf-8",
        )
    except OSError as exc:
        logger.add(sys.stderr, level=level)
        logger.warning(
            f"Cannot write service log to {log_dir}: {exc} — logging to stderr only"
        )

    return logger
