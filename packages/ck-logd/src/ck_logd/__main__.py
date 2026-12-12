from __future__ import annotations

import json
import os
import signal
import time
from datetime import datetime, timezone
from pathlib import Path

import click
import yaml
from loguru import logger

from ck_contracts.logging import setup_service_logging
from ck_contracts.paths import StoragePaths, resolve_local_path
from ck_logd.quota import QuotaConfig, scan_all_services


def _lock_path() -> Path:
    return resolve_local_path("logd", "logd.lock")


def _pid_path() -> Path:
    return resolve_local_path("logd", "logd.pid")


def _meta_path() -> Path:
    return resolve_local_path("logd", "logd.meta.json")


def acquire_singleton() -> None:
    lock = _lock_path()
    lock.parent.mkdir(parents=True, exist_ok=True)
    if lock.exists():
        try:
            old_pid = int(lock.read_text(encoding="utf-8").strip())
            os.kill(old_pid, 0)
            raise click.ClickException(f"ck-logd already running (pid {old_pid})")
        except (ProcessLookupError, ValueError):
            lock.unlink(missing_ok=True)

    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    _pid_path().write_text(str(os.getpid()), encoding="utf-8")
    _meta_path().write_text(
        json.dumps(
            {
                "pid": os.getpid(),
                "owner": "standalone",
                "started_at": datetime.now(timezone.utc).isoformat(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def release_singleton() -> None:
    _lock_path().unlink(missing_ok=True)
    _pid_path().unlink(missing_ok=True)


def load_quota_config(path: Path) -> QuotaConfig:
    with path.open(encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    return QuotaConfig.from_dict(raw, ssd_root=StoragePaths.from_env().ssd_root)


def run_daemon(config_path: Path, once: bool = False) -> None:
    setup_service_logging("logd")
    cfg = load_quota_config(config_path)
    logger.info(f"ck-logd started; scan every {cfg.scan_interval_sec}s")

    stop = False

    def _handle(_sig, _frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)

    while not stop:
        freed = scan_all_services(cfg)
        if freed:
            logger.info(f"Reclaimed {freed} bytes across log services")
        if once:
            break
        time.sleep(cfg.scan_interval_sec)

    logger.info("ck-logd stopped")


@click.group()
def main() -> None:
    pass


@main.command("serve")
@click.option("--config", "config_path", default="config/logd/quota.yaml", type=click.Path(exists=True))
@click.option("--once", is_flag=True, help="Run one scan then exit (for tests)")
def serve(config_path: str, once: bool) -> None:
    """Run log quota daemon with singleton lock."""
    if not once:
        acquire_singleton()
    try:
        run_daemon(Path(config_path), once=once)
    finally:
        if not once:
            release_singleton()


if __name__ == "__main__":
    main()
