from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StoragePaths:
    ssd_root: Path
    local_root: Path
    logs_root: Path
    warehouse_root: Path
    backtest_root: Path
    audit_root: Path

    @classmethod
    def from_env(cls) -> StoragePaths:
        ssd = Path(os.environ.get("CK_SSD_ROOT", "/Volumes/OWC4T/ck-platform-data"))
        local = Path(os.environ.get("CK_LOCAL_ROOT", "runtime"))
        return cls(
            ssd_root=ssd,
            local_root=local,
            logs_root=ssd / "logs",
            warehouse_root=ssd / "warehouse",
            backtest_root=ssd / "backtest",
            audit_root=ssd / "audit",
        )

    def ensure_ssd_mounted(self) -> None:
        """Fail fast when SSD data root is missing (tiered storage)."""
        if not self.ssd_root.exists():
            raise FileNotFoundError(
                f"CK_SSD_ROOT not mounted or missing: {self.ssd_root}. "
                "Mount external SSD or set CK_SSD_ROOT."
            )


def resolve_logs_path(
    service: str,
    *,
    lane_id: str | None = None,
    account_id: str | None = None,
) -> Path:
    base = StoragePaths.from_env().logs_root / service
    if lane_id:
        return base / "lanes" / lane_id
    if account_id:
        return base / "accounts" / account_id
    return base


def resolve_local_path(*parts: str) -> Path:
    root = StoragePaths.from_env().local_root
    return root.joinpath(*parts)
