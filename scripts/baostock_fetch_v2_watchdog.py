#!/usr/bin/env python3
"""Watchdog for baostock_fetch_v2 — kills worker on stale heartbeat, restarts until done."""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
for _pkg in ("ck-contracts", "ck-data"):
    _src = _REPO / "packages" / _pkg / "src"
    if _src.exists() and str(_src) not in sys.path:
        sys.path.insert(0, str(_src))

from ck_contracts.paths import resolve_local_path  # noqa: E402

FETCH_SCRIPT = _REPO / "scripts" / "baostock_fetch_v2.py"
LOG_DIR = _REPO / "runtime" / "logs"


def _cache_tag(start: str, end: str) -> str:
    return f"{start}_{end}".replace("-", "")


def progress_path(start: str, end: str) -> Path:
    return resolve_local_path("cache", f"baostock_v2_{_cache_tag(start, end)}.json")


def heartbeat_path() -> Path:
    return resolve_local_path("cache", "baostock_v2_heartbeat.json")


def watchdog_heartbeat_path() -> Path:
    return resolve_local_path("cache", "baostock_v2_watchdog_hb.json")


def worker_pid_path(start: str, end: str) -> Path:
    return resolve_local_path("cache", f"baostock_v2_{_cache_tag(start, end)}.pid")


def log(msg: str, log_file: Path) -> None:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | {msg}"
    print(line, flush=True)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def touch_watchdog_heartbeat(*, worker_pid: int | None = None) -> None:
    path = watchdog_heartbeat_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "at": datetime.now(timezone.utc).isoformat(),
        "pid": os.getpid(),
        "worker_pid": worker_pid,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def read_heartbeat_age() -> float | None:
    path = heartbeat_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        at = datetime.fromisoformat(data["at"])
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - at).total_seconds()
    except (KeyError, ValueError, json.JSONDecodeError):
        return None


def progress_pct(start: str, end: str, expected_total: int) -> tuple[int, int, float]:
    path = progress_path(start, end)
    if not path.exists():
        return 0, expected_total, 0.0
    data = json.loads(path.read_text(encoding="utf-8"))
    done = len(data.get("done", []))
    total = int(data.get("total") or expected_total)
    pct = (done / total * 100) if total else 0.0
    return done, total, pct


def kill_worker(start: str, end: str) -> None:
    pid_file = worker_pid_path(start, end)
    if pid_file.exists():
        try:
            pid = int(pid_file.read_text().strip())
            os.kill(pid, signal.SIGTERM)
            time.sleep(2)
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        except (ValueError, ProcessLookupError, PermissionError):
            pass
        pid_file.unlink(missing_ok=True)

    # legacy v1 batch workers for same date range
    subprocess.run(
        ["pkill", "-f", f"_fetch_batch.py.*{start}"],
        check=False,
        capture_output=True,
    )


def is_complete(start: str, end: str, expected_total: int) -> bool:
    done, total, _ = progress_pct(start, end, expected_total)
    if total > 0 and done >= total:
        return True
    if expected_total > 0 and done >= expected_total:
        return True
    path = progress_path(start, end)
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("status") == "done":
            return True
        skipped = len(
            [s for s in data.get("failed", {}) if s not in data.get("done", [])]
        )
        denom = int(data.get("total") or expected_total or total)
        if denom > 0 and (done + skipped) >= denom * 0.999:
            return True
    return False


def start_worker(
    start: str,
    end: str,
    symbols_file: Path | None,
    batch_size: int,
    log_file: Path,
) -> subprocess.Popen:
    py = _REPO / ".venv" / "bin" / "python"
    if not py.exists():
        py = Path(sys.executable)
    cmd = [
        str(py),
        str(FETCH_SCRIPT),
        "--start",
        start,
        "--end",
        end,
        "--batch-size",
        str(batch_size),
        "--resume",
    ]
    if symbols_file:
        cmd.extend(["--symbols-file", str(symbols_file)])

    out = open(log_file, "a", encoding="utf-8")  # noqa: SIM115
    proc = subprocess.Popen(
        cmd,
        cwd=str(_REPO),
        stdout=out,
        stderr=subprocess.STDOUT,
        env={**os.environ.copy(), "PYTHONUNBUFFERED": "1"},
    )
    return proc


def run_watchdog(
    *,
    start: str,
    end: str,
    symbols_file: Path | None,
    batch_size: int,
    stall_threshold: float,
    check_interval: float,
    expected_total: int,
) -> int:
    log_file = LOG_DIR / f"baostock_v2_{_cache_tag(start, end)}.log"
    watchdog_log = LOG_DIR / f"baostock_v2_watchdog_{_cache_tag(start, end)}.log"

    log(f"watchdog start {start}..{end} stall={stall_threshold}s interval={check_interval}s", watchdog_log)
    touch_watchdog_heartbeat()

    worker: subprocess.Popen | None = None

    try:
        while True:
            try:
                touch_watchdog_heartbeat(worker_pid=worker.pid if worker else None)

                if is_complete(start, end, expected_total):
                    log("DONE — watchdog exit", watchdog_log)
                    if worker and worker.poll() is None:
                        worker.terminate()
                    return 0

                hb_age = read_heartbeat_age()
                worker_dead = worker is not None and worker.poll() is not None
                worker_stale = hb_age is not None and hb_age > stall_threshold
                need_start = worker is None or worker_dead

                if worker is not None and worker_stale and worker.poll() is None:
                    log(f"STALE heartbeat {hb_age:.0f}s — killing worker pid={worker.pid}", watchdog_log)
                    kill_worker(start, end)
                    worker.kill()
                    worker = None
                    need_start = True

                if need_start:
                    done, total, pct = progress_pct(start, end, expected_total)
                    log(f"START worker progress={done}/{total} ({pct:.1f}%) hb_age={hb_age}", watchdog_log)
                    kill_worker(start, end)
                    worker = start_worker(start, end, symbols_file, batch_size, log_file)
                    worker_pid_path(start, end).write_text(str(worker.pid), encoding="utf-8")
                else:
                    done, total, pct = progress_pct(start, end, expected_total)
                    log(
                        f"OK worker pid={worker.pid if worker else '?'} "
                        f"progress={done}/{total} ({pct:.1f}%) hb_age={hb_age}",
                        watchdog_log,
                    )
            except Exception as exc:
                log(f"ERROR loop: {exc}", watchdog_log)
                kill_worker(start, end)
                if worker is not None and worker.poll() is None:
                    worker.kill()
                worker = None

            time.sleep(check_interval)
    except KeyboardInterrupt:
        log("watchdog interrupted — stopping worker", watchdog_log)
        kill_worker(start, end)
        if worker and worker.poll() is None:
            worker.terminate()
        return 130


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--symbols-file", type=Path, default=None)
    parser.add_argument("--batch-size", type=int, default=80)
    parser.add_argument("--stall-threshold", type=float, default=120.0)
    parser.add_argument("--check-interval", type=float, default=30.0)
    parser.add_argument("--expected-total", type=int, default=7273)
    args = parser.parse_args()
    raise SystemExit(
        run_watchdog(
            start=args.start,
            end=args.end,
            symbols_file=args.symbols_file,
            batch_size=args.batch_size,
            stall_threshold=args.stall_threshold,
            check_interval=args.check_interval,
            expected_total=args.expected_total,
        )
    )


if __name__ == "__main__":
    main()
