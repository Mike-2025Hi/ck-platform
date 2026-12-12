"""Shared ingest/backfill helpers."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from ck_contracts.paths import StoragePaths, resolve_local_path

from ck_data.cleaner import DataCleaner
from ck_data.sources.registry import get_source
from ck_data.trading_calendar import is_trading_day, last_closed_trading_day, next_trading_day
from ck_data.warehouse import Warehouse, WarehouseWriter


def min_coverage_count(symbol_count: int) -> int:
    if symbol_count <= 0:
        return 0
    return min(
        symbol_count,
        max(int(symbol_count * 0.95), symbol_count - 50, 1),
    )


def last_complete_date(
    warehouse: Warehouse,
    symbols: list[str],
    *,
    through: str | None = None,
) -> str | None:
    """Latest trading date with min coverage for every symbol on that day."""
    import datetime as dt

    cursor = through or warehouse.last_available_date()
    if not cursor or not symbols:
        return None
    need = min_coverage_count(len(symbols))
    d = pd.Timestamp(cursor).date()
    for _ in range(400):
        if is_trading_day(d):
            ds = d.isoformat()
            n = len(warehouse.get_symbols_complete_for_range(symbols, ds, ds))
            if n >= need:
                return ds
        d -= dt.timedelta(days=1)
    return None


def project_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "config" / "storage.yaml").exists():
            return parent
    return Path.cwd()


def load_last_refresh() -> dict[str, Any]:
    path = resolve_local_path("ingest", "last_refresh.json")
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def write_last_refresh(*, success_date: str | None, status: str) -> Path:
    path = resolve_local_path("ingest", "last_refresh.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "last_success_date": success_date,
        "last_run_at": datetime.now(timezone.utc).isoformat(),
        "status": status,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def write_quality_report(
    *,
    ingest_id: str,
    status: str,
    symbol_count: int,
    row_count: int,
    corrupt_rows: int,
    alerts: dict[str, Any],
) -> Path:
    path = resolve_local_path("ingest", "quality_report.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "ingest_id": ingest_id,
        "status": status,
        "symbol_count": symbol_count,
        "row_count": row_count,
        "corrupt_rows": corrupt_rows,
        "alerts": alerts,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def resolve_universe(cfg: dict[str, Any]) -> list[str]:
    universe = cfg.get("universe", {})
    if symbols := universe.get("symbols"):
        return list(symbols)
    if symbols_file := universe.get("symbols_file"):
        path = project_root() / symbols_file
        return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    source_name = universe.get("source", cfg.get("source", "baostock"))
    src = get_source(source_name)
    try:
        return src.fetch_universe()
    finally:
        src.close()


def resolve_date_range(
    cfg: dict[str, Any],
    mode: str,
    warehouse: Warehouse,
    *,
    symbols: list[str] | None = None,
) -> tuple[str, str]:
    end = last_closed_trading_day().isoformat()
    if mode == "full":
        start = cfg.get("start_date", "2020-01-01")
        return start, end

    wh_latest = warehouse.last_available_date()
    if wh_latest:
        if symbols:
            need = min_coverage_count(len(symbols))
            have = len(warehouse.get_symbols_complete_for_range(symbols, wh_latest, wh_latest))
            if have < need:
                start = wh_latest
            else:
                start = next_trading_day(pd.Timestamp(wh_latest).date()).isoformat()
        else:
            start = next_trading_day(pd.Timestamp(wh_latest).date()).isoformat()
    else:
        last = load_last_refresh().get("last_success_date")
        if last:
            start = next_trading_day(pd.Timestamp(last).date()).isoformat()
        else:
            start = cfg.get("start_date", "2020-01-01")
    return start, end


def fetch_clean_save(
    *,
    symbols: list[str],
    start_date: str,
    end_date: str,
    source_name: str,
    paths: StoragePaths,
    use_resumable: bool = True,
    warehouse: Warehouse | None = None,
) -> tuple[pd.DataFrame, DataCleaner]:
    writer = WarehouseWriter(paths=paths)
    cleaner = DataCleaner()
    source = get_source(source_name)

    try:
        if use_resumable and hasattr(source, "fetch_daily_resumable"):
            raw = source.fetch_daily_resumable(
                symbols,
                start_date,
                end_date,
                warehouse=warehouse,
            )
        else:
            raw = source.fetch_daily(symbols, start_date, end_date)
    finally:
        source.close()

    if raw.empty:
        return raw, cleaner

    cleaned = cleaner.process(raw)
    writer.save_daily(cleaned)
    return cleaned, cleaner


def consensus_last_date(
    df: pd.DataFrame,
    *,
    date_col: str = "date",
    group_col: str = "symbol",
    min_coverage_ratio: float = 0.8,
) -> pd.Timestamp | None:
    """Pick the latest date with sufficient symbol coverage (avoids partial ingest days)."""
    if df.empty or date_col not in df.columns:
        return None
    work = df.copy()
    work[date_col] = pd.to_datetime(work[date_col])
    per_day = work.groupby(date_col)[group_col].nunique()
    if per_day.empty:
        return None
    threshold = int(per_day.max() * min_coverage_ratio)
    eligible = per_day[per_day >= threshold]
    return eligible.index.max() if not eligible.empty else per_day.idxmax()


def last_consensus_warehouse_date(
    warehouse: Warehouse,
    *,
    min_coverage_ratio: float = 0.8,
) -> str | None:
    """Latest daily partition date where symbol count meets coverage threshold."""
    daily_dir = warehouse.root / "daily"
    if not daily_dir.exists():
        return None
    frames: list[pd.DataFrame] = []
    for year_dir in sorted(daily_dir.iterdir(), reverse=True):
        if not year_dir.is_dir():
            continue
        for parq in sorted(year_dir.glob("*.parquet"), reverse=True):
            try:
                part = pd.read_parquet(parq, columns=["symbol", "date"])
            except Exception:
                continue
            if not part.empty:
                frames.append(part)
            if len(frames) >= 3:
                break
        if len(frames) >= 3:
            break
    if not frames:
        return None
    combined = pd.concat(frames, ignore_index=True)
    last = consensus_last_date(combined, min_coverage_ratio=min_coverage_ratio)
    return last.strftime("%Y-%m-%d") if last is not None else None


def count_domain_rows(paths: StoragePaths, domain: str = "daily") -> int:
    if domain != "daily":
        return 0
    base = paths.warehouse_root / "daily"
    if not base.exists():
        return 0
    total = 0
    for year_dir in base.iterdir():
        if not year_dir.is_dir():
            continue
        for parq in year_dir.glob("*.parquet"):
            try:
                total += len(pd.read_parquet(parq, columns=["symbol"]))
            except Exception:
                continue
    return total
