"""Historical backfill CLI (spec §16.6)."""
from __future__ import annotations

import json
from pathlib import Path

from ck_contracts.config_loader import load_yaml
from ck_contracts.logging import setup_service_logging
from ck_contracts.paths import StoragePaths, resolve_local_path
from loguru import logger

from ck_data.manifest import append_manifest_record, new_ingest_id
from ck_data.pipeline import (
    count_domain_rows,
    fetch_clean_save,
    project_root,
    write_quality_report,
)
from ck_data.warehouse import Warehouse


def run_backfill(
    *,
    source: str,
    domain: str,
    start: str,
    end: str,
    symbols: list[str] | None = None,
    symbols_file: Path | None = None,
    config_path: Path | None = None,
) -> int:
    setup_service_logging("data")
    paths = StoragePaths.from_env()

    try:
        paths.ensure_ssd_mounted()
    except FileNotFoundError as exc:
        logger.error(str(exc))
        return 1

    if domain != "daily":
        logger.error(f"unsupported domain {domain!r} in Phase 1")
        return 2

    if config_path and config_path.exists():
        load_yaml(config_path)

    symbol_list = list(symbols or [])
    if symbols_file:
        symbol_list.extend(
            line.strip()
            for line in symbols_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    if not symbol_list:
        logger.error("backfill requires --symbols or --symbols-file")
        return 3

    ingest_id = new_ingest_id()
    logger.info(
        f"backfill {ingest_id}: source={source} domain={domain} "
        f"symbols={len(symbol_list)} range={start}..{end}"
    )

    try:
        warehouse = Warehouse(paths=paths)
        cleaned, cleaner = fetch_clean_save(
            symbols=symbol_list,
            start_date=start,
            end_date=end,
            source_name=source,
            paths=paths,
            use_resumable=True,
            warehouse=warehouse,
        )
    except Exception as exc:
        logger.exception(f"backfill failed: {exc}")
        _write_backfill_manifest(paths, ingest_id, status="failed")
        return 4

    alerts = cleaner.build_alerts(end)
    write_quality_report(
        ingest_id=ingest_id,
        status="success" if not cleaned.empty else "empty",
        symbol_count=int(cleaned["symbol"].nunique()) if not cleaned.empty else 0,
        row_count=len(cleaned),
        corrupt_rows=int(cleaned["_is_corrupt"].sum()) if "_is_corrupt" in cleaned.columns else 0,
        alerts=alerts,
    )
    append_manifest_record(
        paths,
        ingest_id=ingest_id,
        run_type="backfill",
        domain_row_counts={"daily": count_domain_rows(paths)},
        status="success" if not cleaned.empty else "empty",
    )
    _write_backfill_manifest(paths, ingest_id, status="success")
    logger.info(f"backfill complete: {len(cleaned)} rows")
    return 0


def _write_backfill_manifest(paths: StoragePaths, ingest_id: str, *, status: str) -> None:
    path = resolve_local_path("backfill", "manifest.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "latest_backfill_id": ingest_id,
        "status": status,
        "domain_row_counts": {"daily": count_domain_rows(paths)},
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def default_config_path() -> Path:
    return project_root() / "config" / "data" / "backfill.yaml"
