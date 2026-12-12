"""One-shot migration from quant-engine warehouse partitions."""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from ck_contracts.logging import setup_service_logging
from ck_contracts.paths import StoragePaths
from loguru import logger

from ck_data.manifest import append_manifest_record, new_ingest_id
from ck_data.pipeline import write_last_refresh

DEFAULT_QUANT_ENGINE_ROOT = Path.home() / "Projects" / "quant-engine"
ALL_DOMAINS = ("daily", "valuation", "archive")


@dataclass(frozen=True)
class MigrateEntry:
    domain: str
    src: Path
    dest: Path
    size: int


def _normalize_domains(domains: list[str] | tuple[str, ...]) -> list[str]:
    normalized = [d.strip().lower() for d in domains if d.strip()]
    unknown = sorted(set(normalized) - set(ALL_DOMAINS))
    if unknown:
        raise ValueError(f"unknown migrate domains: {', '.join(unknown)}")
    return normalized


def _walk_parquet_partitions(source_root: Path) -> list[tuple[Path, Path]]:
    if not source_root.exists():
        raise FileNotFoundError(f"migrate source missing: {source_root}")
    entries: list[tuple[Path, Path]] = []
    for src in sorted(source_root.rglob("*.parquet")):
        if src.is_file():
            entries.append((src, src.relative_to(source_root)))
    return entries


def _collect_domain_entries(
    domain: str,
    *,
    quant_engine_root: Path,
    archive_root: Path | None,
    warehouse_root: Path,
) -> list[MigrateEntry]:
    if domain == "daily":
        source_root = quant_engine_root / "data" / "warehouse" / "daily"
        target_root = warehouse_root / "daily"
    elif domain == "valuation":
        source_root = quant_engine_root / "data" / "warehouse" / "valuation"
        target_root = warehouse_root / "valuation"
    elif domain == "archive":
        if archive_root is None:
            logger.warning("archive domain requested but --from-archive not provided; skipping")
            return []
        source_root = archive_root
        target_root = warehouse_root / "archive" / "daily_pre2020"
    else:
        raise ValueError(f"unsupported domain: {domain}")

    entries: list[MigrateEntry] = []
    for src, rel in _walk_parquet_partitions(source_root):
        dest = target_root / rel
        entries.append(
            MigrateEntry(
                domain=domain,
                src=src,
                dest=dest,
                size=src.stat().st_size,
            )
        )
    return entries


def _should_copy(entry: MigrateEntry, *, resume: bool) -> bool:
    if not entry.dest.exists():
        return True
    if resume and entry.dest.stat().st_size == entry.size:
        return False
    return True


def _scan_max_daily_date(warehouse_root: Path) -> str | None:
    """Return latest date in daily partitions (newest year/month file only)."""
    daily_dir = warehouse_root / "daily"
    if not daily_dir.exists():
        return None

    year_dirs = sorted(
        (p for p in daily_dir.iterdir() if p.is_dir() and p.name.isdigit()),
        key=lambda p: int(p.name),
        reverse=True,
    )
    for year_dir in year_dirs:
        parqs = sorted(
            year_dir.glob("*.parquet"),
            key=lambda p: int(p.stem) if p.stem.isdigit() else -1,
            reverse=True,
        )
        for parq in parqs:
            try:
                df = pd.read_parquet(parq, columns=["date"])
            except Exception:
                continue
            if df.empty:
                continue
            max_d = pd.to_datetime(df["date"]).max()
            return max_d.strftime("%Y-%m-%d")
    return None


def _count_parquet_rows(base: Path) -> int:
    if not base.exists():
        return 0
    total = 0
    for parq in base.rglob("*.parquet"):
        if not parq.is_file():
            continue
        try:
            total += len(pd.read_parquet(parq, columns=["symbol"]))
        except Exception:
            try:
                total += len(pd.read_parquet(parq))
            except Exception:
                continue
    return total


def _count_parquet_files(base: Path) -> int:
    if not base.exists():
        return 0
    return sum(1 for p in base.rglob("*.parquet") if p.is_file())


def _build_domain_row_counts(paths: StoragePaths, domains: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for domain in domains:
        if domain == "daily":
            counts["daily"] = _count_parquet_rows(paths.warehouse_root / "daily")
        elif domain == "valuation":
            counts["valuation"] = _count_parquet_rows(paths.warehouse_root / "valuation")
        elif domain == "archive":
            counts["archive"] = _count_parquet_files(
                paths.warehouse_root / "archive" / "daily_pre2020"
            )
    return counts


def _finalize_migrate(paths: StoragePaths, domains: list[str]) -> None:
    max_date = _scan_max_daily_date(paths.warehouse_root)
    domain_row_counts = _build_domain_row_counts(paths, domains)
    ingest_id = new_ingest_id()
    write_last_refresh(success_date=max_date, status="success")
    append_manifest_record(
        paths,
        ingest_id=ingest_id,
        run_type="migrate",
        domain_row_counts=domain_row_counts,
        status="success",
    )


def plan_migrate(
    quant_engine_root: Path | str,
    archive_root: Path | str | None,
    domains: list[str] | tuple[str, ...],
    *,
    dry_run: bool = True,
) -> dict:
    """Walk source partitions and return a copy plan summary."""
    del dry_run
    qe_root = Path(quant_engine_root)
    archive = Path(archive_root) if archive_root is not None else None
    domain_list = _normalize_domains(domains)
    paths = StoragePaths.from_env()
    warehouse_root = paths.warehouse_root

    entries: list[MigrateEntry] = []
    domain_stats: dict[str, dict[str, int]] = {}
    for domain in domain_list:
        try:
            domain_entries = _collect_domain_entries(
                domain,
                quant_engine_root=qe_root,
                archive_root=archive,
                warehouse_root=warehouse_root,
            )
        except FileNotFoundError:
            if domain == "archive" and archive is None:
                domain_stats[domain] = {"files": 0, "bytes": 0}
                continue
            raise
        entries.extend(domain_entries)
        domain_stats[domain] = {
            "files": len(domain_entries),
            "bytes": sum(item.size for item in domain_entries),
        }

    total_bytes = sum(entry.size for entry in entries)
    return {
        "files_to_copy": len(entries),
        "bytes": total_bytes,
        "domains": domain_stats,
        "entries": entries,
    }


def run_migrate(
    quant_engine_root: Path | str,
    archive_root: Path | str | None,
    domains: list[str] | tuple[str, ...],
    *,
    dry_run: bool = False,
    yes: bool = False,
    resume: bool = False,
) -> int:
    """Copy warehouse partitions from quant-engine into CK_SSD_ROOT."""
    setup_service_logging("data")
    paths = StoragePaths.from_env()

    try:
        paths.ensure_ssd_mounted()
    except FileNotFoundError as exc:
        logger.error(str(exc))
        return 1

    if not dry_run and not yes:
        logger.error("actual migrate requires --yes (or use --dry-run)")
        return 2

    try:
        plan = plan_migrate(
            quant_engine_root=quant_engine_root,
            archive_root=archive_root,
            domains=domains,
            dry_run=dry_run,
        )
    except (FileNotFoundError, ValueError) as exc:
        logger.error(str(exc))
        return 3

    entries: list[MigrateEntry] = plan["entries"]
    to_copy = [entry for entry in entries if _should_copy(entry, resume=resume)]
    skipped = len(entries) - len(to_copy)

    logger.info(
        f"migrate plan: domains={list(plan['domains'].keys())} "
        f"files={plan['files_to_copy']} bytes={plan['bytes']} "
        f"pending={len(to_copy)} skipped={skipped} dry_run={dry_run}"
    )

    if dry_run:
        for entry in to_copy[:20]:
            logger.info(f"  would copy [{entry.domain}] {entry.src} -> {entry.dest}")
        if len(to_copy) > 20:
            logger.info(f"  ... and {len(to_copy) - 20} more files")
        return 0

    copied = 0
    copied_bytes = 0
    for entry in to_copy:
        entry.dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(entry.src, entry.dest)
        copied += 1
        copied_bytes += entry.size
        if copied % 50 == 0 or copied == len(to_copy):
            logger.info(f"migrate progress: {copied}/{len(to_copy)} files ({copied_bytes} bytes)")

    logger.info(
        f"migrate complete: copied={copied} skipped={skipped} bytes={copied_bytes}"
    )
    _finalize_migrate(paths, _normalize_domains(domains))
    return 0
