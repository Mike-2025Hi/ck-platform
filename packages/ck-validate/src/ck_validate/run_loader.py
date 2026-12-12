"""Load research run artifacts without importing ck-research."""
from __future__ import annotations

import gzip
import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from ck_contracts.paths import StoragePaths


@dataclass
class RunContext:
    lane_id: str
    run_id: str
    manifest: dict
    results: pd.DataFrame
    run_dir: Path

    def iter_combo_details(self) -> list[dict]:
        details_dir = self.run_dir / "details"
        if not details_dir.exists():
            return []
        out: list[dict] = []
        for path in sorted(details_dir.glob("*.json.gz")):
            with gzip.open(path, "rt", encoding="utf-8") as f:
                out.append(json.load(f))
        return out

    def all_trades(self) -> list[dict]:
        trades: list[dict] = []
        for detail in self.iter_combo_details():
            trades.extend(detail.get("trades", []))
        return trades

    def best_combo_id(self) -> str | None:
        """Highest Sharpe combo in results (fallback: total_return)."""
        if self.results.empty:
            return None
        for col in ("sharpe", "oos_sharpe", "total_return"):
            if col in self.results.columns:
                idx = self.results[col].idxmax()
                if pd.notna(idx):
                    return str(self.results.loc[idx, "combo_id"])
        return str(self.results.iloc[0]["combo_id"])

    def load_regime_ic(self, combo_id: str) -> dict | None:
        path = self.run_dir / "analysis" / f"regime_ic_{combo_id}.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))


class RunLoader:
    def __init__(self, lane_id: str, paths: StoragePaths | None = None):
        self.lane_id = lane_id
        self.paths = paths or StoragePaths.from_env()
        self.runs_dir = self.paths.backtest_root / "lanes" / lane_id / "runs"
        self.runs_dir.mkdir(parents=True, exist_ok=True)

    def load(self, run_id: str) -> RunContext:
        run_dir = self.runs_dir / run_id
        if not run_dir.exists():
            raise FileNotFoundError(f"Run {run_id} not found under lane {self.lane_id}")
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        results_path = run_dir / "results.parquet"
        results = pd.read_parquet(results_path) if results_path.exists() else pd.DataFrame()
        return RunContext(self.lane_id, run_id, manifest, results, run_dir)

    def list_pending_run_ids(self) -> list[str]:
        pending_path = self.paths.local_root / "research" / "lanes" / self.lane_id / "pending_validation.json"
        if not pending_path.exists():
            return []
        payload = json.loads(pending_path.read_text(encoding="utf-8"))
        return [
            row["run_id"]
            for row in payload.get("runs", [])
            if row.get("status") == "pending"
        ]
