#!/usr/bin/env python3
"""Warehouse schema migration template (R-25)."""
from __future__ import annotations

import argparse
import json

from ck_contracts.paths import StoragePaths

MIGRATIONS: dict[str, str] = {
    # "1→2": "add_column_adj_factor",
}


def migrate_manifest(warehouse_root, target_version: int, *, dry_run: bool = False) -> None:
    manifest_path = warehouse_root / "manifest.json"
    if not manifest_path.exists():
        print(f"No manifest at {manifest_path}, nothing to migrate.")
        return

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    current = int(manifest.get("schema_version", 1))
    if current >= target_version:
        print(f"Schema v{current} >= target v{target_version}, no migration needed.")
        return

    print(f"Migrating warehouse from schema v{current} to v{target_version}")
    for step in range(current, target_version):
        key = f"{step}\u2192{step + 1}"
        if key not in MIGRATIONS:
            print(f"  No migration defined for {key}, skipping.")
            continue
        print(f"  Running migration: {MIGRATIONS[key]}")

    manifest["schema_version"] = target_version
    if dry_run:
        print("  Dry run — manifest not written.")
    else:
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  Manifest updated at {manifest_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Warehouse schema migration")
    parser.add_argument("--from", dest="from_ver", type=int, required=True)
    parser.add_argument("--to", type=int, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.from_ver >= args.to:
        raise SystemExit("--from must be less than --to")

    paths = StoragePaths.from_env()
    migrate_manifest(paths.warehouse_root, target_version=args.to, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
