"""Warehouse freshness status CLI."""
from __future__ import annotations

import json

from ck_contracts.paths import StoragePaths, resolve_local_path
from ck_contracts.logging import setup_service_logging
from loguru import logger

from ck_data.manifest import read_manifest
from ck_data.pipeline import count_domain_rows, load_last_refresh
from ck_data.warehouse import Warehouse


def run_status(*, json_output: bool = False) -> int:
    setup_service_logging("data")
    paths = StoragePaths.from_env()
    warehouse = Warehouse(paths=paths)
    last_refresh = load_last_refresh()
    manifest = read_manifest(paths)
    payload = {
        "last_refresh": last_refresh,
        "warehouse_snapshot_id": manifest.get("warehouse_snapshot_id"),
        "latest_ingest_id": manifest.get("latest_ingest_id"),
        "domain_row_counts": {"daily": count_domain_rows(paths)},
        "latest_trade_date": warehouse.last_available_date(),
    }

    if json_output:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    logger.info(f"warehouse_snapshot_id={payload['warehouse_snapshot_id']}")
    logger.info(f"last_success_date={last_refresh.get('last_success_date')}")
    logger.info(f"latest_trade_date={payload['latest_trade_date']}")
    logger.info(f"daily_rows={payload['domain_row_counts']['daily']}")

    backfill_manifest = resolve_local_path("backfill", "manifest.json")
    if backfill_manifest.exists():
        logger.info(f"backfill_manifest={backfill_manifest}")
    return 0
