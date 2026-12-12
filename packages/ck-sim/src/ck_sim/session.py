"""Intraday sim session scheduler."""
from __future__ import annotations

import time
from pathlib import Path

from ck_contracts.logging import setup_service_logging
from ck_contracts.session import is_session_open, session_should_exit
from loguru import logger

from ck_sim.quotes_guard import ensure_fresh_quotes
from ck_sim.score_batch import load_scoring_config, run_score_batch
from ck_sim.supervisor import list_accounts, run_supervisor

# Poll while waiting for session open — avoids quant-style blind 30min sleep past 09:30.
_POLL_SEC = 30


def run_score_batch_all() -> int:
    rc = 0
    for account_id in list_accounts():
        try:
            run_score_batch(account_id)
        except Exception as exc:
            logger.error(f"score-batch failed for {account_id}: {exc}")
            rc = 1
    return rc


def run_session_once() -> int:
    score_rc = run_score_batch_all()
    if is_session_open():
        ensure_fresh_quotes()
    sup_rc = run_supervisor()
    return score_rc or sup_rc


def _sleep_between_iterations(interval_sec: int) -> None:
    """Wait for the next loop tick.

    Outside session (pre-open, lunch): poll every ``_POLL_SEC`` so a 09:14 launch
    does not blind-sleep 30 minutes and miss the 09:30 open.

    Inside session: sleep until ``interval_sec`` elapses since this call.
    """
    next_interval = time.monotonic() + interval_sec
    was_open = is_session_open()
    while True:
        if session_should_exit():
            return
        open_now = is_session_open()
        if not was_open and open_now:
            logger.info("session open detected — running next iteration")
            return
        if open_now and time.monotonic() >= next_interval:
            return
        if not open_now and time.monotonic() >= next_interval:
            return
        remaining = max(0.0, next_interval - time.monotonic())
        time.sleep(min(_POLL_SEC, remaining) if open_now else _POLL_SEC)
        was_open = open_now


def run_session(*, once: bool = False, config_path: Path | None = None) -> int:
    setup_service_logging("sim")
    if config_path is not None:
        from ck_contracts.config_loader import load_yaml

        cfg = load_yaml(config_path)
    else:
        cfg = load_scoring_config()
    interval_min = int(cfg.get("interval_min", 30))
    interval_sec = interval_min * 60

    while True:
        if not once and session_should_exit():
            logger.info("session end reached (>= 15:05)")
            return 0

        if is_session_open() or once:
            rc = run_session_once()
            if rc != 0:
                logger.warning(f"session iteration returned {rc}")
        else:
            logger.debug("outside session window; skipping score+supervisor")

        if once:
            return 0

        _sleep_between_iterations(interval_sec)
