"""Research lane isolation and preflight."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from ck_contracts.config_loader import load_yaml
from ck_contracts.paths import StoragePaths, resolve_local_path
from ck_data.trading_calendar import last_closed_trading_day, trading_day_range


def project_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "config" / "storage.yaml").exists():
            return parent
    return Path.cwd()


@dataclass(frozen=True)
class LaneContext:
    lane_id: str
    kb_path: Path
    progress_path: Path
    runs_root: Path
    lane_config_path: Path
    config: dict

    @classmethod
    def from_config(
        cls,
        lane_id: str,
        *,
        config_root: Path | None = None,
        paths: StoragePaths | None = None,
    ) -> LaneContext:
        root = config_root or project_root()
        storage = paths or StoragePaths.from_env()
        lane_dir = root / "config" / "research" / "lanes" / lane_id
        lane_config_path = lane_dir / "lane.yaml"
        config = load_yaml(lane_config_path)
        lane_root = storage.local_root / "research" / "lanes" / lane_id
        return cls(
            lane_id=lane_id,
            kb_path=lane_root / "kb.parquet",
            progress_path=lane_root / "progress.json",
            runs_root=storage.backtest_root / "lanes" / lane_id / "runs",
            lane_config_path=lane_config_path,
            config=config,
        )

    def preflight_data(self, *, now: datetime | None = None) -> tuple[bool, str]:
        """Fail fast when ingest freshness violates lane policy (spec §16.5.2)."""
        data_cfg = self.config.get("data", {})
        max_stale_days = int(data_cfg.get("max_stale_days", 1))
        required_domains = data_cfg.get("required_domains", ["daily"])
        if "daily" not in required_domains:
            return False, "lane requires daily domain in required_domains"

        refresh_path = resolve_local_path("ingest", "last_refresh.json")
        if not refresh_path.exists():
            return False, "missing runtime/ingest/last_refresh.json; run ck-data ingest"

        payload = json.loads(refresh_path.read_text(encoding="utf-8"))
        if payload.get("status") != "success":
            return False, f"last ingest status={payload.get('status')!r}"

        last_success = payload.get("last_success_date")
        if not last_success:
            return False, "last_refresh missing last_success_date"

        last_closed = last_closed_trading_day()
        last_success_date = datetime.strptime(last_success, "%Y-%m-%d").date()
        day_after_success = last_success_date + timedelta(days=1)
        stale_trading_days = len(
            trading_day_range(day_after_success.isoformat(), last_closed.isoformat())
        )
        if stale_trading_days > max_stale_days:
            return (
                False,
                f"warehouse stale ({last_success}); max_stale_days={max_stale_days}",
            )
        return True, "ok"
