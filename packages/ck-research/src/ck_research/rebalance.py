"""Rebalance scheduling — align trend backtests with quant weekly / sim thresholds."""
from __future__ import annotations

from dataclasses import dataclass, replace

import pandas as pd


@dataclass(frozen=True)
class ExecutionConfig:
    rebalance_freq: str = "weekly"
    top_k: int = 10
    buy_score_min: float | None = None
    sell_score_max: float | None = None
    max_buys_per_cycle: int | None = None
    position_ratio: float | None = None

    def use_score_thresholds(self, scoring_mode: str) -> bool:
        if scoring_mode != "percentile":
            return False
        return self.buy_score_min is not None or self.sell_score_max is not None


def get_rebalance_dates(dates: pd.DatetimeIndex, freq: str) -> pd.DatetimeIndex:
    """Map research freq names to rebalance calendar (quant BacktestRunner parity)."""
    if dates.empty:
        return pd.DatetimeIndex([])

    normalized = str(freq or "weekly").strip().lower()
    series = pd.Series(1, index=pd.DatetimeIndex(dates).sort_values().unique())

    if normalized in ("d", "daily", "day"):
        return series.index
    if normalized in ("w", "weekly", "week"):
        return series.resample("W-FRI").last().dropna().index
    if normalized in ("m", "monthly", "month", "me"):
        return series.resample("ME").last().dropna().index

    return series.resample(normalized).last().dropna().index


def rebalance_freq_from_hold_days(hold_days: int | None) -> str | None:
    if hold_days is None:
        return None
    if hold_days <= 1:
        return "daily"
    if hold_days >= 20:
        return "monthly"
    return "weekly"


def resolve_execution_config(
    combo: dict,
    *,
    grid_cfg: dict | None = None,
    lane_cfg: dict | None = None,
    defaults: dict | None = None,
) -> ExecutionConfig:
    """Merge execution settings: defaults < lane < grid < combo."""
    merged: dict = {}
    for source in (defaults or {}, (lane_cfg or {}).get("execution", {})):
        merged.update(source)
    if grid_cfg:
        merged.update(grid_cfg.get("execution", {}))
        if freq := grid_cfg.get("rebalance_freq"):
            merged["rebalance_freq"] = freq
        if top_k := grid_cfg.get("top_k"):
            merged["top_k"] = top_k
        if hold := grid_cfg.get("hold_days"):
            if mapped := rebalance_freq_from_hold_days(int(hold)):
                merged.setdefault("rebalance_freq", mapped)
        merged.update(grid_cfg.get("pinned_eval", {}))
    for key in (
        "rebalance_freq",
        "top_k",
        "buy_score_min",
        "sell_score_max",
        "max_buys_per_cycle",
        "position_ratio",
    ):
        if key in combo:
            merged[key] = combo[key]

    return ExecutionConfig(
        rebalance_freq=str(merged.get("rebalance_freq", "weekly")),
        top_k=int(merged.get("top_k", 10)),
        buy_score_min=_optional_float(merged.get("buy_score_min")),
        sell_score_max=_optional_float(merged.get("sell_score_max")),
        max_buys_per_cycle=_optional_int(merged.get("max_buys_per_cycle")),
        position_ratio=_optional_float(merged.get("position_ratio")),
    )


def merge_execution_for_combo(
    base: ExecutionConfig,
    combo: dict,
    *,
    scoring_mode: str,
) -> ExecutionConfig:
    cfg = resolve_execution_config(combo, defaults={
        "rebalance_freq": base.rebalance_freq,
        "top_k": base.top_k,
        "buy_score_min": base.buy_score_min,
        "sell_score_max": base.sell_score_max,
        "max_buys_per_cycle": base.max_buys_per_cycle,
        "position_ratio": base.position_ratio,
    })
    if not cfg.use_score_thresholds(scoring_mode):
        return replace(
            cfg,
            buy_score_min=None,
            sell_score_max=None,
            max_buys_per_cycle=None,
            position_ratio=None,
        )
    return cfg


def signal_at(signal_df: pd.DataFrame, dt: pd.Timestamp) -> pd.Series | None:
    """Forward-fill signals to rebalance date (quant _get_signal_at parity)."""
    valid = signal_df[signal_df.index <= dt]
    if valid.empty:
        return None
    row = valid.iloc[-1].dropna()
    if row.empty:
        return None
    return row


def _optional_float(value: object) -> float | None:
    if value is None or value == "":
        return None
    return float(value)


def _optional_int(value: object) -> int | None:
    if value is None or value == "":
        return None
    return int(value)
