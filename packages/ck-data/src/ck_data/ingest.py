"""Nightly ingest CLI (spec §16.3)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from ck_contracts.config_loader import load_yaml
from ck_contracts.logging import setup_service_logging
from ck_contracts.paths import StoragePaths
from loguru import logger

from ck_data.manifest import append_manifest_record, new_ingest_id
from ck_data.pipeline import (
    fetch_clean_save,
    count_domain_rows,
    load_last_refresh,
    project_root,
    resolve_date_range,
    resolve_universe,
    write_last_refresh,
    write_quality_report,
    min_coverage_count,
    last_complete_date,
)
from ck_data.warehouse import Warehouse


def run_ingest(
    config_path: Path,
    *,
    mode: str | None = None,
    yes: bool = False,
    catch_up_only: bool = False,
) -> int:
    setup_service_logging("data")
    paths = StoragePaths.from_env()

    try:
        paths.ensure_ssd_mounted()
    except FileNotFoundError as exc:
        logger.error(str(exc))
        return 1

    cfg = load_yaml(config_path)
    effective_mode = mode or cfg.get("mode", "incremental")
    if effective_mode == "full" and not yes:
        logger.error("full ingest requires --yes")
        return 2

    if catch_up_only and not cfg.get("schedule", {}).get("catch_up_on_start", True):
        logger.warning("catch_up_on_start disabled in config")

    warehouse = Warehouse(paths=paths)
    symbols = resolve_universe(cfg)
    if not symbols:
        logger.error("universe resolved to empty symbol list")
        write_last_refresh(success_date=load_last_refresh().get("last_success_date"), status="failed")
        return 3

    start_date, end_date = resolve_date_range(cfg, effective_mode, warehouse, symbols=symbols)
    if start_date > end_date:
        wh_latest = warehouse.last_available_date()
        logger.info(
            f"already up to date "
            f"(warehouse={wh_latest}, last_refresh={load_last_refresh().get('last_success_date')})"
        )
        if wh_latest:
            write_last_refresh(success_date=wh_latest, status="success")
        return 0

    source_name = cfg.get("source", "baostock")
    ingest_id = new_ingest_id()
    wh_before = warehouse.last_available_date()
    logger.info(
        f"ingest {ingest_id}: mode={effective_mode} source={source_name} "
        f"symbols={len(symbols)} range={start_date}..{end_date} "
        f"warehouse_before={wh_before}"
    )

    try:
        cleaned, cleaner = fetch_clean_save(
            symbols=symbols,
            start_date=start_date,
            end_date=end_date,
            source_name=source_name,
            paths=paths,
            warehouse=warehouse,
        )
    except Exception as exc:
        logger.exception(f"ingest failed: {exc}")
        write_last_refresh(
            success_date=load_last_refresh().get("last_success_date"),
            status="failed",
        )
        append_manifest_record(
            paths,
            ingest_id=ingest_id,
            run_type="ingest",
            domain_row_counts={"daily": count_domain_rows(paths)},
            status="failed",
        )
        return 4

    if cleaned.empty:
        logger.warning("ingest produced no rows")
        write_last_refresh(
            success_date=wh_before or load_last_refresh().get("last_success_date"),
            status="failed",
        )
        return 5

    wh_after = warehouse.last_available_date()
    min_coverage = min_coverage_count(len(symbols))
    complete_on_latest = (
        warehouse.get_symbols_complete_for_range(symbols, wh_after, wh_after)
        if wh_after
        else set()
    )
    warehouse_stale = (
        wh_before is not None
        and wh_after is not None
        and pd.Timestamp(wh_after) <= pd.Timestamp(wh_before)
    )
    latest_incomplete = wh_after and len(complete_on_latest) < min_coverage
    if latest_incomplete:
        good_date = last_complete_date(warehouse, symbols, through=wh_after) or wh_before
        logger.error(
            f"ingest incomplete on latest day {wh_after}: "
            f"{len(complete_on_latest)}/{len(symbols)} "
            f"(need>={min_coverage})"
        )
        write_last_refresh(success_date=good_date, status="failed")
        append_manifest_record(
            paths,
            ingest_id=ingest_id,
            run_type="ingest",
            domain_row_counts={"daily": count_domain_rows(paths)},
            status="failed",
        )
        return 7

    if warehouse_stale:
        complete = warehouse.get_symbols_complete_for_range(symbols, start_date, end_date)
        if len(complete) < min_coverage:
            logger.error(
                f"ingest made no warehouse progress "
                f"(before={wh_before} after={wh_after}, "
                f"complete={len(complete)}/{len(symbols)} for {start_date}..{end_date})"
            )
            write_last_refresh(
                success_date=wh_before,
                status="failed",
            )
            append_manifest_record(
                paths,
                ingest_id=ingest_id,
                run_type="ingest",
                domain_row_counts={"daily": count_domain_rows(paths)},
                status="failed",
            )
            return 6

    success_date = last_complete_date(warehouse, symbols, through=wh_after) or wh_after or wh_before or end_date

    symbol_count = int(cleaned["symbol"].nunique())
    if symbol_count < len(symbols) * 0.5:
        logger.warning(
            f"ingest coverage low: {symbol_count}/{len(symbols)} symbols "
            f"for {start_date}..{end_date}"
        )

    alerts = cleaner.build_alerts(end_date)
    corrupt_rows = int(cleaned["_is_corrupt"].sum()) if "_is_corrupt" in cleaned.columns else 0
    write_quality_report(
        ingest_id=ingest_id,
        status="success",
        symbol_count=int(cleaned["symbol"].nunique()),
        row_count=len(cleaned),
        corrupt_rows=corrupt_rows,
        alerts=alerts,
    )
    write_last_refresh(success_date=success_date, status="success")
    append_manifest_record(
        paths,
        ingest_id=ingest_id,
        run_type="ingest",
        domain_row_counts={"daily": count_domain_rows(paths)},
        status="success",
    )
    logger.info(
        f"ingest complete: {len(cleaned)} rows, corrupt={corrupt_rows}, "
        f"warehouse={success_date}"
    )
    return 0


def default_config_path() -> Path:
    return project_root() / "config" / "data" / "ingest.yaml"
