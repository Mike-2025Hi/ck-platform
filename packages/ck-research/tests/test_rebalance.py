from __future__ import annotations

import pandas as pd

from ck_research.rebalance import (
    ExecutionConfig,
    get_rebalance_dates,
    merge_execution_for_combo,
    resolve_execution_config,
    signal_at,
)


def test_get_rebalance_dates_weekly_friday():
    idx = pd.date_range("2024-01-02", periods=20, freq="B")
    weekly = get_rebalance_dates(idx, "weekly")
    assert len(weekly) < len(idx)
    assert all(d.weekday() == 4 for d in weekly)


def test_get_rebalance_dates_daily():
    idx = pd.date_range("2024-01-02", periods=10, freq="B")
    daily = get_rebalance_dates(idx, "daily")
    assert len(daily) == len(idx)


def test_signal_at_forward_fills():
    signal_df = pd.DataFrame(
        {"A": [1.0, 2.0], "B": [3.0, 4.0]},
        index=pd.to_datetime(["2024-01-02", "2024-01-08"]),
    )
    row = signal_at(signal_df, pd.Timestamp("2024-01-05"))
    assert row is not None
    assert row["A"] == 1.0


def test_resolve_execution_config_lane_and_grid():
    cfg = resolve_execution_config(
        {},
        grid_cfg={"rebalance_freq": "weekly", "top_k": 8, "pinned_eval": {"max_buys_per_cycle": 2}},
        lane_cfg={"execution": {"buy_score_min": 80, "sell_score_max": 30}},
    )
    assert cfg.rebalance_freq == "weekly"
    assert cfg.top_k == 8
    assert cfg.buy_score_min == 80
    assert cfg.max_buys_per_cycle == 2


def test_merge_execution_disables_thresholds_for_raw():
    base = ExecutionConfig(buy_score_min=80, sell_score_max=30)
    merged = merge_execution_for_combo(base, {}, scoring_mode="raw")
    assert merged.buy_score_min is None
    assert merged.sell_score_max is None


def test_merge_execution_keeps_thresholds_for_percentile():
    base = ExecutionConfig(buy_score_min=80, sell_score_max=30)
    merged = merge_execution_for_combo(base, {}, scoring_mode="percentile")
    assert merged.buy_score_min == 80
