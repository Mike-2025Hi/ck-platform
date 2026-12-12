"""Full-A batch scoring + rankings snapshot (watch-market spec §5.1)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from ck_contracts.config_loader import load_yaml
from ck_contracts.paths import resolve_local_path
from ck_contracts.versions import bump_version, file_version

from ck_sim.engine import SimEngine
from ck_sim.score import build_scores, percentile_scores
from ck_sim.universe import resolve_universe_symbols


def _consensus_last_date(combined: pd.DataFrame, *, min_coverage_ratio: float = 0.8) -> pd.Timestamp:
    per_day = combined.groupby("date")["symbol"].nunique()
    threshold = int(per_day.max() * min_coverage_ratio)
    eligible = per_day[per_day >= threshold]
    if eligible.empty:
        return per_day.idxmax()
    return eligible.index.max()


def _project_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "config" / "sim" / "scoring.yaml").exists():
            return parent
    return Path.cwd()


def load_scoring_config() -> dict:
    return load_yaml(_project_root() / "config" / "sim" / "scoring.yaml")


def scores_dir(account_id: str) -> Path:
    return resolve_local_path("scores", account_id)


def latest_scores_path(account_id: str) -> Path:
    return scores_dir(account_id) / "latest.parquet"


def timeseries_scores_path(account_id: str) -> Path:
    return scores_dir(account_id) / "timeseries.parquet"


def rankings_path(account_id: str) -> Path:
    return scores_dir(account_id) / "rankings.json"


def meta_path(account_id: str) -> Path:
    return scores_dir(account_id) / "meta.json"


def _chunked(items: list[str], size: int) -> list[list[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def build_rankings_payload(
    account_id: str,
    latest: pd.DataFrame,
    *,
    top_n: int,
    combo_id: str | None = None,
) -> dict:
    if latest.empty:
        return {
            "account_id": account_id,
            "combo_id": combo_id,
            "scored_at": datetime.now(timezone.utc).isoformat(),
            "universe_size": 0,
            "top_n": top_n,
            "items": [],
        }
    ranked = latest.sort_values("score", ascending=False).head(top_n)
    items = []
    for rank, (_, row) in enumerate(ranked.iterrows(), start=1):
        item = {
            "rank": rank,
            "symbol": row["symbol"],
            "score": round(float(row["score"]), 6),
            "sector_ids": None,
        }
        if "raw_score" in row and pd.notna(row["raw_score"]):
            item["raw_score"] = round(float(row["raw_score"]), 6)
        items.append(item)
    scored_at = datetime.now(timezone.utc).isoformat()
    if not latest.empty:
        scored_at = pd.Timestamp(latest["date"].max()).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "account_id": account_id,
        "combo_id": combo_id,
        "scored_at": scored_at,
        "universe_size": int(latest["symbol"].nunique()) if not latest.empty else 0,
        "top_n": top_n,
        "items": items,
    }


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _append_timeseries(account_id: str, latest: pd.DataFrame) -> None:
    if latest.empty:
        return
    path = timeseries_scores_path(account_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        existing = pd.read_parquet(path)
        combined = pd.concat([existing, latest], ignore_index=True)
        combined = combined.drop_duplicates(subset=["date", "symbol"], keep="last")
    else:
        combined = latest
    combined.to_parquet(path, index=False)


def run_score_batch(account_id: str, *, top_n: int | None = None) -> Path:
    engine = SimEngine.from_account(account_id)
    factors = list(engine.config.get("factors", ["momentum_20"]))
    expected_hash = engine.config.get("factor_formula_hash")
    if expected_hash:
        from ck_contracts.factors import factor_formula_hash

        computed = factor_formula_hash(factors)
        if computed != expected_hash:
            raise RuntimeError(
                f"factor_formula_hash mismatch for {account_id}: "
                f"yaml={expected_hash!r} computed={computed!r}"
            )

    cfg = load_scoring_config()
    lookback_days = int(engine.config.get("lookback_days", 60))
    end = datetime.now().strftime("%Y-%m-%d")
    start = (datetime.now() - pd.Timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    combo_id = engine.config.get("combo_id", "sim")
    universe_cfg = engine.config.get("universe") or {}
    universe_mode = universe_cfg.get("mode", "legacy")

    symbols = resolve_universe_symbols(engine.config, as_of=end)
    if not symbols:
        raise RuntimeError("account universe is empty")

    score_parts: list[pd.DataFrame] = []
    for chunk in _chunked(symbols, 200):
        part = build_scores(
            account_id,
            symbols=chunk,
            start=start,
            end=end,
            factors=factors,
            combo_id=combo_id,
        )
        if not part.empty:
            score_parts.append(part)

    combined = pd.concat(score_parts, ignore_index=True) if score_parts else pd.DataFrame()
    if combined.empty:
        latest = combined
    else:
        combined["date"] = pd.to_datetime(combined["date"])
        last_date = _consensus_last_date(combined)
        latest = combined[combined["date"] == last_date].copy()
        if "raw_score" in latest.columns:
            latest["score"] = percentile_scores(latest["raw_score"])

    out_dir = scores_dir(account_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    latest.to_parquet(latest_scores_path(account_id), index=False)
    _append_timeseries(account_id, latest)

    top = top_n or int(cfg.get("top_n_display", 800))
    rankings = build_rankings_payload(account_id, latest, top_n=top, combo_id=combo_id)
    _atomic_write_json(rankings_path(account_id), rankings)

    interval_min = int(cfg.get("interval_min", 30))
    meta = {
        "account_id": account_id,
        "combo_id": combo_id,
        "factors": factors,
        "universe_mode": universe_mode,
        "scored_at": rankings["scored_at"],
        "universe_size": len(symbols),
        "interval_min": interval_min,
        "top_n": top,
    }
    _atomic_write_json(meta_path(account_id), meta)

    bump_version(
        "scores",
        {
            "version": file_version(rankings_path(account_id)),
            "scored_at": rankings["scored_at"],
            "universe_size": len(symbols),
            "rankings_count": len(rankings["items"]),
        },
        subkey=account_id,
    )
    return rankings_path(account_id)
