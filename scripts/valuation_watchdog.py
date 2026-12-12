#!/usr/bin/env python3
"""Watchdog for ck-data valuation backfill — restart on crash or stale heartbeat."""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta, date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "ck-data" / "src"))
sys.path.insert(0, str(ROOT / "packages" / "ck-contracts" / "src"))

from ck_contracts.paths import resolve_local_path  # noqa: E402
from ck_data.warehouse import Warehouse  # noqa: E402

PROGRESS_PATH = resolve_local_path("cache", "valuation_fetch_progress.json")
LOG_PATH = resolve_local_path("logs", "valuation_fetch_watchdog.log")
PID_PATH = resolve_local_path("cache", "valuation_fetch_watchdog.pid")
HEARTBEAT_TIMEOUT_SEC = 900
POLL_SEC = 60
MAX_RESTARTS = 100


def _log(msg: str) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now().isoformat()} | {msg}"
    print(line, flush=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def _read_progress() -> dict:
    if not PROGRESS_PATH.exists():
        return {}
    try:
        return json.loads(PROGRESS_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _fetch_start(fetch_args: list[str]) -> str:
    if "--start" in fetch_args:
        idx = fetch_args.index("--start")
        if idx + 1 < len(fetch_args):
            return fetch_args[idx + 1]
    return "2020-01-01"


def _fetch_end(fetch_args: list[str]) -> str:
    if "--end" in fetch_args:
        idx = fetch_args.index("--end")
        if idx + 1 < len(fetch_args):
            return fetch_args[idx + 1]
    latest = Warehouse().last_available_date()
    return latest or date.today().isoformat()


def _backfill_complete(prog: dict, *, fetch_args: list[str]) -> bool:
    start = _fetch_start(fetch_args)
    end = _fetch_end(fetch_args)
    missing = Warehouse().get_symbols_missing_valuation(since=start, end=end)
    if not missing:
        return True
    if prog.get("status") != "done":
        return False
    done_set = set(prog.get("done", []))
    return all(sym in done_set for sym in missing)


def _heartbeat_stale(prog: dict) -> bool:
    hb = prog.get("heartbeat_at")
    if not hb:
        return False
    try:
        return datetime.now() - datetime.fromisoformat(hb) > timedelta(seconds=HEARTBEAT_TIMEOUT_SEC)
    except ValueError:
        return True


def _start_fetch(extra_args: list[str]) -> subprocess.Popen:
    cmd = [sys.executable, "-m", "ck_data", "backfill", "--domain", "valuation"]
    if "--resume" not in extra_args:
        cmd.append("--resume")
    cmd.extend(extra_args)
    _log(f"start: {' '.join(cmd)}")
    stdout_path = LOG_PATH.parent / "valuation_fetch_stdout.log"
    env = os.environ.copy()
    env["PYTHONPATH"] = ":".join([
        str(ROOT / "packages" / "ck-contracts" / "src"),
        str(ROOT / "packages" / "ck-data" / "src"),
    ])
    return subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        env=env,
        stdout=open(stdout_path, "a"),
        stderr=subprocess.STDOUT,
    )


def run_watchdog(fetch_args: list[str]) -> None:
    restarts = 0
    proc: subprocess.Popen | None = None

    def _stop(signum, frame):
        del signum, frame
        if proc and proc.poll() is None:
            proc.terminate()
        sys.exit(0)

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    while restarts < MAX_RESTARTS:
        prog = _read_progress()
        if _backfill_complete(prog, fetch_args=fetch_args):
            _log("backfill complete, watchdog exit")
            return

        if proc is None or proc.poll() is not None:
            if proc is not None:
                _log(f"child exited code={proc.returncode}, restart ({restarts + 1})")
                restarts += 1
                time.sleep(15)
            proc = _start_fetch(fetch_args)
            time.sleep(POLL_SEC)
            continue

        prog = _read_progress()
        if _heartbeat_stale(prog):
            _log("heartbeat stale, restarting")
            proc.terminate()
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
            restarts += 1
            proc = None
            continue

        _log(
            f"running done={prog.get('done_count', '?')}/{prog.get('total', '?')} "
            f"current={prog.get('current', '')} pid={proc.pid}"
        )
        time.sleep(POLL_SEC)

    _log(f"max restarts reached ({MAX_RESTARTS})")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--daemon", action="store_true")
    parser.add_argument(
        "--fetch-args",
        default="--start 2020-01-01",
        help="Extra args passed to ck-data backfill --domain valuation",
    )
    args = parser.parse_args()
    fetch_args = args.fetch_args.split()

    if args.daemon:
        PID_PATH.parent.mkdir(parents=True, exist_ok=True)
        if PID_PATH.exists():
            old = int(PID_PATH.read_text().strip() or "0")
            if _pid_alive(old):
                print(f"watchdog already running pid={old}")
                return
        child = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--fetch-args", args.fetch_args],
            cwd=str(ROOT),
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        PID_PATH.write_text(str(child.pid))
        print(f"valuation watchdog started pid={child.pid}")
        return

    run_watchdog(fetch_args)


if __name__ == "__main__":
    main()
