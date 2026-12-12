"""FactorKB — combo knowledge base (Parquet)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from loguru import logger

from ck_research.worker import EvalResult

_COLUMNS = [
    "combo_id",
    "strategy_id",
    "factors",
    "source",
    "generation_round",
    "latest_sharpe",
    "latest_calmar",
    "latest_max_dd",
    "total_evaluations",
    "created_at",
    "updated_at",
]


def make_factors_key(factors: list[str]) -> str:
    """Canonical key for dedup: sorted, joined."""
    return "|".join(sorted(factors))


class FactorKB:
    def __init__(self, path: Path | str):
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_exists()

    def _ensure_exists(self) -> None:
        if not self._path.exists():
            pd.DataFrame(columns=_COLUMNS).to_parquet(self._path, index=False)

    def _load(self) -> pd.DataFrame:
        return pd.read_parquet(self._path)

    def _save(self, df: pd.DataFrame) -> None:
        df.to_parquet(self._path, index=False)

    @staticmethod
    def _normalize_factors(factors) -> list[str]:
        if hasattr(factors, "tolist"):
            factors = factors.tolist()
        return sorted(list(factors))

    def reuse_grid_ids(self, combos: list[dict]) -> None:
        """Match generated IDs to existing deduplicated KB rows before evaluation."""
        known = {
            (r.strategy_id, make_factors_key(r.factors)): r.combo_id
            for r in self._load().itertuples()
        }
        for combo in combos:
            if combo.get("source") == "grid":
                key = (combo["strategy_id"], make_factors_key(combo["factors"]))
                if key in known:
                    combo["combo_id"] = known[key]

    def add_combos(self, combos: list[dict]) -> int:
        if not combos:
            return 0
        existing = self._load()
        added = 0
        now = datetime.now(timezone.utc).isoformat()
        rows: list[dict] = []
        seen_keys: set[tuple[str, str]] = {
            (r["strategy_id"], make_factors_key(self._normalize_factors(r["factors"])))
            for _, r in existing.iterrows()
        }

        for combo in combos:
            factors = self._normalize_factors(combo.get("factors", []))
            strategy_id = combo.get("strategy_id", "")
            key = (strategy_id, make_factors_key(factors))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            rows.append({
                "combo_id": combo.get("combo_id", str(uuid.uuid4())),
                "strategy_id": strategy_id,
                "factors": factors,
                "source": combo.get("source", "unknown"),
                "generation_round": combo.get("generation_round", 0),
                "latest_sharpe": None,
                "latest_calmar": None,
                "latest_max_dd": None,
                "total_evaluations": 0,
                "created_at": combo.get("created_at", now),
                "updated_at": now,
            })
            added += 1

        if rows:
            combined = pd.concat([existing, pd.DataFrame(rows, columns=_COLUMNS)], ignore_index=True)
            self._save(combined)
            logger.info(f"FactorKB: added {added} combos, total {len(combined)}")

        return added

    def get_combo(self, combo_id: str) -> dict | None:
        df = self._load()
        match = df[df["combo_id"] == combo_id]
        if match.empty:
            return None
        row = match.iloc[0]
        return {
            "combo_id": row["combo_id"],
            "strategy_id": row["strategy_id"],
            "factors": self._normalize_factors(row["factors"]),
            "source": row.get("source"),
        }

    def get_by_strategy(self, strategy_id: str) -> pd.DataFrame:
        df = self._load()
        return df[df["strategy_id"] == strategy_id]

    def get_all(self) -> pd.DataFrame:
        return self._load()

    def update_scores(self, combo_id: str, scores: dict) -> None:
        df = self._load()
        mask = df["combo_id"] == combo_id
        if not mask.any():
            logger.warning(f"FactorKB: combo {combo_id} not found, cannot update scores")
            return
        idx = df[mask].index[0]
        df.at[idx, "latest_sharpe"] = scores.get("sharpe", scores.get("total_return"))
        df.at[idx, "latest_calmar"] = scores.get("calmar")
        df.at[idx, "latest_max_dd"] = scores.get("max_dd")
        df.at[idx, "total_evaluations"] = int(df.at[idx, "total_evaluations"]) + 1
        df.at[idx, "updated_at"] = datetime.now(timezone.utc).isoformat()
        self._save(df)

    def update_metrics(self, results: list[EvalResult | dict]) -> None:
        for result in results:
            if hasattr(result, "combo_id"):
                combo_id = result.combo_id
                metrics = result.metrics or {}
            else:
                combo_id = result.get("combo_id")
                metrics = result.get("metrics", {}) or {}
            if not combo_id or not metrics:
                continue
            self.update_scores(combo_id, metrics)

    def import_combos_from_json(self, json_path: Path, *, strategy_id: str) -> int:
        import json

        payload = json.loads(json_path.read_text(encoding="utf-8"))
        combos: list[dict] = []
        for entry in payload.get("combos", []):
            combos.append({
                "combo_id": entry["combo_id"],
                "strategy_id": strategy_id,
                "factors": entry["factors"],
                "source": entry.get("source", "import"),
            })
        return self.add_combos(combos)
