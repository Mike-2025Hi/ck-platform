from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path



@dataclass
class QuotaConfig:
    logs_root: Path
    max_file_mb: int
    quota_bytes: int
    reclaim_bytes: int
    scan_interval_sec: int
    service_paths: list[str]

    @classmethod
    def from_dict(cls, raw: dict, *, ssd_root: Path) -> QuotaConfig:
        logs_root = Path(str(raw.get("logs_root", "${ssd_root}/logs")).replace("${ssd_root}", str(ssd_root)))
        quota_gb = float(raw.get("default_quota_gb", 10))
        reclaim_gb = float(raw.get("default_reclaim_gb", 1))
        services = []
        for item in raw.get("services", []):
            if isinstance(item, dict):
                services.append(str(item.get("path", "")))
            else:
                services.append(str(item))
        return cls(
            logs_root=logs_root,
            max_file_mb=int(raw.get("max_file_mb", 500)),
            quota_bytes=int(quota_gb * 1024**3),
            reclaim_bytes=int(reclaim_gb * 1024**3),
            scan_interval_sec=int(raw.get("scan_interval_sec", 60)),
            service_paths=[p for p in services if p and "*" not in p],
        )


def dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for f in path.rglob("*"):
        if f.is_file():
            total += f.stat().st_size
    return total


def reclaim_service_dir(
    service_dir: Path,
    *,
    quota_bytes: int,
    reclaim_bytes: int,
) -> int:
    """Delete oldest log files until at least reclaim_bytes freed or under quota."""
    if not service_dir.exists():
        return 0
    freed = 0
    while dir_size(service_dir) > quota_bytes and freed < reclaim_bytes:
        files = sorted(
            (f for f in service_dir.rglob("*") if f.is_file()),
            key=lambda p: p.stat().st_mtime,
        )
        if not files:
            break
        victim = files[0]
        size = victim.stat().st_size
        victim.unlink(missing_ok=True)
        freed += size
    return freed


def scan_all_services(cfg: QuotaConfig) -> int:
    total_freed = 0
    for rel in cfg.service_paths:
        service_dir = cfg.logs_root / rel
        total_freed += reclaim_service_dir(
            service_dir,
            quota_bytes=cfg.quota_bytes,
            reclaim_bytes=cfg.reclaim_bytes,
        )
    return total_freed


def scan_and_reclaim(logs_root: Path, config: dict) -> list[str]:
    """Scan service log directories and reclaim space from those over quota."""
    quota_bytes = int(float(config.get("default_quota_gb", 10)) * 1024**3)
    reclaim_bytes = int(float(config.get("default_reclaim_gb", 1)) * 1024**3)
    deleted: list[str] = []
    for svc in config.get("services", []):
        rel = svc["path"] if isinstance(svc, dict) else str(svc)
        service_dir = logs_root / rel
        if not service_dir.exists():
            continue
        freed = 0
        while dir_size(service_dir) > quota_bytes and freed < reclaim_bytes:
            files = sorted(
                (f for f in service_dir.rglob("*") if f.is_file()),
                key=lambda p: p.stat().st_mtime,
            )
            if not files:
                break
            victim = files[0]
            size = victim.stat().st_size
            deleted.append(str(victim))
            victim.unlink(missing_ok=True)
            freed += size
    return deleted
