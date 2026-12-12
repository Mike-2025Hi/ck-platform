"""Lane-scoped ResultStore and pending validation queue."""
from __future__ import annotations

import gzip
import json
from datetime import datetime, timezone
from typing import Any

import pandas as pd
from loguru import logger

from ck_research.lane import LaneContext
from ck_research.worker import EvalResult


class ResultStore:
    def __init__(self, lane: LaneContext):
        self.lane = lane
        self.runs_dir = lane.runs_root
        self.runs_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _val(item: Any, key: str, default=None):
        if hasattr(item, key):
            return getattr(item, key)
        if isinstance(item, dict):
            return item.get(key, default)
        return default

    def save_run(self, manifest: dict, results: list[EvalResult | dict]) -> str:
        ts = datetime.now().strftime("%Y-%m-%dT%H_%M")
        mode = manifest.get("mode", "unknown")
        run_dir = self.runs_dir / f"{ts}_{mode}"
        run_dir.mkdir(parents=True, exist_ok=True)
        details_dir = run_dir / "details"
        details_dir.mkdir(exist_ok=True)

        run_id = run_dir.name
        manifest = dict(manifest)
        manifest["run_id"] = run_id
        manifest["lane_id"] = self.lane.lane_id
        manifest["created_at"] = datetime.now(timezone.utc).isoformat()
        manifest.setdefault("validation_status", "pending")

        (run_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        rows = []
        for result in results:
            row = {
                "combo_id": self._val(result, "combo_id"),
                "strategy_id": self._val(result, "strategy_id"),
                "factors": self._val(result, "factors"),
                "window_start": self._val(result, "window_start"),
                "window_end": self._val(result, "window_end"),
            }
            metrics = self._val(result, "metrics", {}) or {}
            row.update(metrics)
            rows.append(row)

        pd.DataFrame(rows).to_parquet(run_dir / "results.parquet", index=False)

        for result in results:
            cid = self._val(result, "combo_id")
            detail = {
                "combo_id": cid,
                "strategy_id": self._val(result, "strategy_id"),
                "factors": self._val(result, "factors"),
                "metrics": self._val(result, "metrics", {}),
                "trades": self._val(result, "trades", []),
            }
            with gzip.open(details_dir / f"{cid}.json.gz", "wt", encoding="utf-8") as f:
                json.dump(detail, f, ensure_ascii=False)

        latest = self.runs_dir / "latest"
        if latest.exists() or latest.is_symlink():
            latest.unlink()
        latest.symlink_to(run_dir.name, target_is_directory=True)

        self._append_pending_validation(run_id, manifest)
        logger.warning(
            f"Run {run_id} 待校验 → ck-validate audit --lane {self.lane.lane_id} --run-id {run_id}"
        )
        logger.info(f"ResultStore: saved run {run_id} ({len(results)} results)")
        return run_id

    def _append_pending_validation(self, run_id: str, manifest: dict) -> None:
        path = self.lane.progress_path.parent / "pending_validation.json"
        if path.exists():
            payload = json.loads(path.read_text(encoding="utf-8"))
        else:
            payload = {"runs": []}

        payload.setdefault("runs", []).append({
            "run_id": run_id,
            "finished_at": manifest.get("created_at"),
            "n_combos": manifest.get("n_combos", 0),
            "status": "pending",
        })
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def load_run_manifest(self, run_id: str) -> dict:
        path = self.runs_dir / run_id / "manifest.json"
        if not path.exists():
            raise FileNotFoundError(f"Run {run_id} not found")
        return json.loads(path.read_text(encoding="utf-8"))

    def load_pending_validation(self) -> dict:
        path = self.lane.progress_path.parent / "pending_validation.json"
        if not path.exists():
            return {"runs": []}
        return json.loads(path.read_text(encoding="utf-8"))

    def write_progress(self, payload: dict) -> None:
        self.lane.progress_path.parent.mkdir(parents=True, exist_ok=True)
        self.lane.progress_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
