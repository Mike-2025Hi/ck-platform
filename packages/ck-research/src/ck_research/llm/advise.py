"""Gather combo context and run LLM advise."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
from ck_contracts.paths import resolve_local_path
from loguru import logger

from ck_research.analyze.ic import _load_combo_row
from ck_research.factors.base import list_factors_for_lane
from ck_research.lane import LaneContext, project_root
from ck_research.llm.deepseek import (
    EMPTY_ADVISE,
    DeepSeekAdvisor,
    LLMUnavailableError,
    load_llm_config,
)
from ck_research.store import ResultStore

_METRIC_COLUMNS = (
    "sharpe",
    "ann_return",
    "max_dd",
    "is_sharpe",
    "is_ann_return",
    "is_max_dd",
    "oos_sharpe",
    "oos_ann_return",
    "oos_max_dd",
    "total_return",
    "total_trades",
)


def llm_advise_path(output_id: str) -> Path:
    return resolve_local_path("research", "llm", f"{output_id}.json")


def _load_optional_analysis(run_dir: Path, prefix: str, combo_id: str) -> dict[str, Any] | None:
    path = run_dir / "analysis" / f"{prefix}_{combo_id}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _metrics_from_row(row: pd.Series) -> dict[str, Any]:
    metrics: dict[str, Any] = {}
    for col in _METRIC_COLUMNS:
        if col in row.index and pd.notna(row[col]):
            metrics[col] = round(float(row[col]), 6)
    return metrics


def gather_combo_context(
    lane_id: str,
    run_id: str,
    combo_id: str,
    *,
    config_root: Path | None = None,
) -> dict[str, Any]:
    root = config_root or project_root()
    lane = LaneContext.from_config(lane_id, config_root=root)
    store = ResultStore(lane)
    manifest = store.load_run_manifest(run_id)
    run_dir = lane.runs_root / run_id
    combo = _load_combo_row(run_dir, combo_id)
    results_path = run_dir / "results.parquet"
    metrics: dict[str, Any] = {}
    if results_path.exists():
        df = pd.read_parquet(results_path)
        match = df[df["combo_id"].astype(str) == combo_id]
        if not match.empty:
            metrics = _metrics_from_row(match.iloc[0])

    ic = _load_optional_analysis(run_dir, "ic", combo_id)
    ic_summary = None
    if ic:
        ic_summary = {
            "ic_mean": ic.get("ic_mean"),
            "ic_ir": ic.get("ic_ir"),
            "quintile_spread": ic.get("quintile_spread"),
            "n_days": ic.get("n_days"),
        }

    marginal = _load_optional_analysis(run_dir, "marginal", combo_id)
    marginal_summary = None
    if marginal:
        marginal_summary = {
            "baseline_sharpe": marginal.get("baseline_sharpe"),
            "contributions": marginal.get("contributions"),
        }

    return {
        "lane_id": lane_id,
        "run_id": run_id,
        "combo_id": combo_id,
        "factors": combo.get("factors") or [],
        "scoring_mode": combo.get("scoring_mode", "raw"),
        "metrics": metrics,
        "ic": ic_summary,
        "marginal": marginal_summary,
        "factor_pool": list_factors_for_lane(lane_id),
        "window_start": manifest.get("window_start"),
        "window_end": manifest.get("window_end"),
    }


def run_llm_advise(
    lane_id: str,
    run_id: str,
    combo_id: str,
    *,
    output_id: str | None = None,
    config_root: Path | None = None,
) -> int:
    """Gather context, call LLM advise, write JSON under runtime/research/llm/."""
    root = config_root or project_root()
    llm_cfg = load_llm_config(config_root=root)
    provider = llm_cfg.get("provider", "off")
    out_id = output_id or combo_id
    out_path = llm_advise_path(out_id)

    try:
        context = gather_combo_context(lane_id, run_id, combo_id, config_root=root)
    except FileNotFoundError as exc:
        logger.error(str(exc))
        return 1

    if provider == "off":
        payload = {
            **EMPTY_ADVISE,
            "provider": "off",
            "lane_id": lane_id,
            "run_id": run_id,
            "combo_id": combo_id,
        }
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        if out_id != combo_id:
            llm_advise_path(combo_id).write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        logger.info(f"LLM provider off — empty advise written: {out_path}")
        return 0

    if provider != "deepseek":
        logger.error(f"unsupported LLM provider: {provider!r}")
        return 2

    advisor = DeepSeekAdvisor.from_config(llm_cfg)
    try:
        advise = advisor.advise(context)
    except LLMUnavailableError as exc:
        logger.error(str(exc))
        return 3

    payload = {
        **advise,
        "provider": provider,
        "lane_id": lane_id,
        "run_id": run_id,
        "combo_id": combo_id,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if out_id != combo_id:
        combo_path = llm_advise_path(combo_id)
        combo_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info(f"LLM advise written: {out_path}")
    return 0
