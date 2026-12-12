"""Ensure runtime/market/quotes.json is fresh before sim execution."""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

from ck_contracts.config_loader import load_yaml
from ck_contracts.quotes_freshness import is_quotes_file_fresh
from ck_contracts.session import is_session_open
from loguru import logger

from ck_sim.score_batch import load_scoring_config


def _project_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "config" / "sim" / "scoring.yaml").exists():
            return parent
    return Path.cwd()


def _freshness_config() -> tuple[int, int]:
    defaults = load_yaml(_project_root() / "config" / "sim" / "defaults.yaml")
    scoring = load_scoring_config()
    max_age = int(scoring.get("quotes_max_age_sec", defaults.get("quotes_max_age_sec", 120)))
    timeout = int(
        scoring.get("quotes_refresh_timeout_sec", defaults.get("quotes_refresh_timeout_sec", 30))
    )
    return max_age, timeout


def _run_market_feed_once() -> None:
    root = _project_root()
    ck_market = root / ".venv" / "bin" / "ck-market"
    if not ck_market.exists():
        logger.warning(f"ck-market CLI missing at {ck_market}")
        return
    env = os.environ.copy()
    env.setdefault("CK_LOCAL_ROOT", str(root / "runtime"))
    subprocess.run(
        [str(ck_market), "feed", "--once"],
        cwd=str(root),
        env=env,
        timeout=120,
        check=False,
    )


def try_kickstart_market_daemon() -> None:
    if not is_session_open():
        return
    running = subprocess.run(
        ["pgrep", "-f", "ckplatform-market|ck_market.*feed"],
        capture_output=True,
        check=False,
    )
    if running.returncode == 0:
        return
    uid = os.getuid()
    subprocess.run(
        ["launchctl", "kickstart", "-k", f"gui/{uid}/com.ckplatform.market"],
        check=False,
        capture_output=True,
    )


def ensure_fresh_quotes() -> bool:
    """Refresh stale quotes via subprocess; return True if fresh enough to trade."""
    max_age, timeout = _freshness_config()
    fresh, reason = is_quotes_file_fresh(max_age_sec=max_age, require_today=True)
    if fresh:
        try_kickstart_market_daemon()
        return True

    logger.warning(f"quotes stale ({reason}); refreshing via ck-market feed --once")
    _run_market_feed_once()

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        fresh, reason = is_quotes_file_fresh(max_age_sec=max_age, require_today=True)
        if fresh:
            logger.info("quotes refreshed successfully")
            try_kickstart_market_daemon()
            return True
        time.sleep(2)

    logger.warning(
        f"quotes still stale after {timeout}s ({reason}) — skipping price-dependent trades"
    )
    return False
