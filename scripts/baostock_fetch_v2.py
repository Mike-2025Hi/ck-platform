#!/usr/bin/env python3
"""Baostock daily fetch CLI — wraps ck_data.sources.baostock_daily with progress files."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
for _pkg in ("ck-contracts", "ck-data"):
    _src = _REPO / "packages" / _pkg / "src"
    if _src.exists() and str(_src) not in sys.path:
        sys.path.insert(0, str(_src))

from ck_contracts.config_loader import load_yaml  # noqa: E402
from ck_contracts.paths import StoragePaths, resolve_local_path  # noqa: E402
from ck_data.pipeline import resolve_universe  # noqa: E402
from ck_data.sources.baostock_daily import BATCH_SIZE, run_daily_fetch  # noqa: E402
from ck_data.warehouse import Warehouse  # noqa: E402


def _cache_tag(start: str, end: str) -> str:
    return f"{start}_{end}".replace("-", "")


def progress_path(start: str, end: str) -> Path:
    return resolve_local_path("cache", f"baostock_v2_{_cache_tag(start, end)}.json")


def heartbeat_path() -> Path:
    return resolve_local_path("cache", "baostock_v2_heartbeat.json")


def worker_pid_path(start: str, end: str) -> Path:
    return resolve_local_path("cache", f"baostock_v2_{_cache_tag(start, end)}.pid")


def load_progress(start: str, end: str) -> dict:
    path = progress_path(start, end)
    if not path.exists():
        return {
            "start": start,
            "end": end,
            "done": [],
            "failed": {},
            "last_success_at": None,
            "last_symbol": None,
        }
    return json.loads(path.read_text(encoding="utf-8"))


def save_progress(state: dict, start: str, end: str) -> None:
    path = progress_path(start, end)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def touch_heartbeat(*, symbol: str, done_count: int, pending_count: int) -> None:
    path = heartbeat_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "at": datetime.now(timezone.utc).isoformat(),
        "pid": os.getpid(),
        "last_symbol": symbol,
        "done_count": done_count,
        "pending_count": pending_count,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def resolve_symbols(symbols_file: Path | None) -> list[str]:
    if symbols_file and symbols_file.exists():
        return [
            ln.strip()
            for ln in symbols_file.read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
    cfg = load_yaml(_REPO / "config" / "data" / "ingest.yaml")
    return resolve_universe(cfg)


def run_fetch(
    *,
    start: str,
    end: str,
    symbols_file: Path | None,
    batch_size: int,
    resume: bool,
) -> int:
    paths = StoragePaths.from_env()
    paths.ensure_ssd_mounted()
    warehouse = Warehouse(paths=paths)
    symbols = resolve_symbols(symbols_file)
    if len(symbols) < 100:
        print(f"ERROR: universe too small ({len(symbols)})", file=sys.stderr)
        return 1

    state = load_progress(start, end) if resume else {
        "start": start,
        "end": end,
        "done": [],
        "failed": {},
        "last_success_at": None,
        "last_symbol": None,
    }
    state["start"] = start
    state["end"] = end
    state["status"] = "running"
    save_progress(state, start, end)
    worker_pid_path(start, end).write_text(str(os.getpid()), encoding="utf-8")

    def on_heartbeat(symbol: str, done_count: int, pending_count: int) -> None:
        save_progress(state, start, end)
        touch_heartbeat(symbol=symbol, done_count=done_count, pending_count=pending_count)

    touch_heartbeat(symbol="-", done_count=len(state.get("done", [])), pending_count=0)

    print(
        f"v2 fetch {start}..{end}: universe={len(symbols)} "
        f"batch={batch_size}",
        flush=True,
    )
    run_daily_fetch(
        symbols,
        start,
        end,
        warehouse=warehouse,
        batch_size=batch_size,
        progress_state=state,
        on_heartbeat=on_heartbeat,
    )

    done_final = set(state.get("done", []))
    skipped_final = set(state.get("failed", {}))
    remaining = [s for s in symbols if s not in done_final and s not in skipped_final]
    state["status"] = "done" if not remaining else "incomplete"
    state["pending_count"] = len(remaining)
    save_progress(state, start, end)
    print(
        f"v2 fetch finished: done={len(done_final)}/{len(symbols)} "
        f"skipped={len(skipped_final)} remaining={len(remaining)}",
        flush=True,
    )
    return 0 if not remaining else 2


def main() -> None:
    parser = argparse.ArgumentParser(description="Baostock daily fetch (progress + heartbeat)")
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--symbols-file", type=Path, default=None)
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    parser.add_argument("--resume", action="store_true", default=True)
    parser.add_argument("--no-resume", dest="resume", action="store_false")
    args = parser.parse_args()
    raise SystemExit(
        run_fetch(
            start=args.start,
            end=args.end,
            symbols_file=args.symbols_file,
            batch_size=args.batch_size,
            resume=args.resume,
        )
    )


if __name__ == "__main__":
    main()
