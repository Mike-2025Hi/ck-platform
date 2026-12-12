"""Baostock PE/PB/PS incremental backfill into warehouse/valuation."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from ck_contracts.logging import setup_service_logging
from ck_contracts.paths import StoragePaths, resolve_local_path
from loguru import logger

from ck_data.symbols import is_index_symbol
from ck_data.warehouse import Warehouse

BATCH_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "_fetch_valuation_batch.py"
BATCH_SIZE = 15
MAX_ROUNDS = 3
BATCH_TIMEOUT = 600


def progress_path() -> Path:
    return resolve_local_path("cache", "valuation_fetch_progress.json")


def load_progress() -> dict:
    path = progress_path()
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {}


def save_progress(state: dict) -> None:
    path = progress_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    state["heartbeat_at"] = datetime.now().isoformat()
    state["pid"] = os.getpid()
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def rows_to_df(sym: str, rows: list[list[str]]) -> pd.DataFrame:
    out = []
    for row in rows:
        if len(row) < 5:
            continue
        pe = float(row[2]) if row[2] not in ("", "None") else float("nan")
        pb = float(row[3]) if row[3] not in ("", "None") else float("nan")
        ps = float(row[4]) if row[4] not in ("", "None") else float("nan")
        out.append({
            "date": row[0],
            "symbol": sym,
            "close": float(row[1]) if row[1] else 0.0,
            "pe_ttm": pe,
            "pb_mrq": pb,
            "ps_ttm": ps,
        })
    if not out:
        return pd.DataFrame()
    df = pd.DataFrame(out)
    df["date"] = pd.to_datetime(df["date"])
    return df


def fetch_batch(symbols: list[str], start: str, end: str) -> dict:
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        cmd = [
            sys.executable,
            str(BATCH_SCRIPT),
            "--symbols",
            ",".join(symbols),
            "--start-date",
            start,
            "--end-date",
            end,
            "--output",
            tmp_path,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=BATCH_TIMEOUT)
        if proc.returncode != 0:
            logger.warning(f"batch exit {proc.returncode}: {proc.stderr[-500:]}")
        with open(tmp_path, encoding="utf-8") as f:
            return json.load(f)
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def resolve_symbols(
    wh: Warehouse,
    start: str,
    *,
    end: str | None,
    resume: bool,
    force: bool,
    limit: int,
) -> list[str]:
    if force:
        syms = sorted(s for s in wh.get_present_symbols(min_date=start) if not is_index_symbol(s))
    else:
        syms = wh.get_symbols_missing_valuation(since=start, end=end)
    if limit > 0:
        syms = syms[:limit]
    return syms


def run_valuation_backfill(
    *,
    start: str,
    end: str | None = None,
    resume: bool = False,
    force: bool = False,
    limit: int = 0,
) -> int:
    setup_service_logging("data")
    paths = StoragePaths.from_env()
    try:
        paths.ensure_ssd_mounted()
    except FileNotFoundError as exc:
        logger.error(str(exc))
        return 1

    wh = Warehouse(paths=paths)
    end_date = end or wh.last_available_date() or date.today().isoformat()

    state = load_progress() if resume else {}
    done_set = set(state.get("done", [])) if resume else set()

    symbols = resolve_symbols(wh, start, end=end_date, resume=resume, force=force, limit=limit)
    if resume:
        symbols = [s for s in symbols if s not in done_set]

    state.update({
        "status": "running",
        "started_at": state.get("started_at") or datetime.now().isoformat(),
        "start": start,
        "end": end_date,
        "total": len(symbols) + len(done_set),
        "done_count": len(done_set),
    })
    save_progress(state)

    logger.info(f"valuation backfill: {len(symbols)} pending (done {len(done_set)}) {start} → {end_date}")

    if not symbols:
        state["status"] = "done"
        save_progress(state)
        logger.info("valuation backfill: nothing to do")
        return 0

    try:
        for i in range(0, len(symbols), BATCH_SIZE):
            batch = symbols[i : i + BATCH_SIZE]
            batch_num = i // BATCH_SIZE + 1
            total_batches = (len(symbols) + BATCH_SIZE - 1) // BATCH_SIZE
            logger.info(f"batch {batch_num}/{total_batches}: {len(batch)} symbols")

            results = None
            for attempt in range(MAX_ROUNDS):
                results = fetch_batch(batch, start, end_date)
                if "_login_error" not in results:
                    break
                logger.warning(f"batch login failed, retry {attempt + 1}/{MAX_ROUNDS}")
                time.sleep(5 * (attempt + 1))

            if results is None or "_login_error" in results:
                raise RuntimeError("Baostock login failed")

            for sym in batch:
                state["current"] = sym
                save_progress(state)
                payload = results.get(sym, {})
                if payload.get("error"):
                    logger.warning(f"{sym}: {payload['error']}")
                    state["errors"] = state.get("errors", 0) + 1
                    continue
                data = payload.get("data")
                if not data:
                    done_set.add(sym)
                    continue
                df = rows_to_df(sym, data)
                if not df.empty:
                    wh.save_valuation(df)
                    state["rows"] = state.get("rows", 0) + len(df)
                done_set.add(sym)
                state["done"] = sorted(done_set)
                state["done_count"] = len(done_set)
                save_progress(state)

            logger.info(f"  cumulative done {len(done_set)} symbols")

        state["status"] = "done"
        state["finished_at"] = datetime.now().isoformat()
        save_progress(state)
        logger.info(f"valuation backfill complete: {len(done_set)} symbols, {state.get('rows', 0)} rows")
        return 0

    except Exception as exc:
        state["status"] = "failed"
        state["last_error"] = str(exc)
        save_progress(state)
        logger.error(f"valuation backfill failed: {exc}\n{traceback.format_exc()}")
        return 2
