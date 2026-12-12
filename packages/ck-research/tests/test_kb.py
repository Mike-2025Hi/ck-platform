from pathlib import Path

import pytest

from ck_research.kb import FactorKB, make_factors_key


def test_make_factors_key_sorted():
    assert make_factors_key(["b", "a"]) == make_factors_key(["a", "b"])


def test_kb_dedup_by_strategy_and_factors_key(tmp_path):
    kb = FactorKB(tmp_path / "kb.parquet")
    c1 = {"combo_id": "a", "strategy_id": "trend", "factors": ["adx_14", "vol_breakout_20"]}
    c2 = {"combo_id": "b", "strategy_id": "trend", "factors": ["vol_breakout_20", "adx_14"]}
    assert kb.add_combos([c1]) == 1
    assert kb.add_combos([c2]) == 0
    assert len(kb.get_all()) == 1


def test_kb_import_validation_combos(tmp_path):
    fixture = Path(__file__).parent / "fixtures" / "validation_combos.json"
    kb = FactorKB(tmp_path / "kb.parquet")
    added = kb.import_combos_from_json(fixture, strategy_id="trend")
    assert added == 2

    df = kb.get_all()
    assert set(df["combo_id"]) == {"sandbox-anchor", "stack-aroon"}
    anchor = kb.get_combo("sandbox-anchor")
    assert anchor is not None
    assert anchor["factors"] == ["adx_14", "vol_breakout_20", "vol_price_trend"]
    assert anchor["strategy_id"] == "trend"

    stack = kb.get_combo("stack-aroon")
    assert stack is not None
    assert len(stack["factors"]) == 4
    assert "aroon_oscillator" in stack["factors"]


def test_kb_update_metrics(tmp_path):
    kb = FactorKB(tmp_path / "kb.parquet")
    kb.add_combos([{
        "combo_id": "tier1-aroon-oos",
        "strategy_id": "trend",
        "factors": ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"],
    }])
    kb.update_metrics([{
        "combo_id": "tier1-aroon-oos",
        "metrics": {"total_return": 0.12, "total_trades": 5},
    }])
    row = kb.get_all().iloc[0]
    assert int(row["total_evaluations"]) == 1
    assert row["latest_sharpe"] == pytest.approx(0.12)


def test_repeat_grid_reuses_id_without_renaming_pins(tmp_path):
    kb = FactorKB(tmp_path / "kb.parquet")
    original = {"combo_id": "first", "strategy_id": "trend", "factors": ["a", "b"]}
    kb.add_combos([original])
    repeat = dict(original, combo_id="new", factors=["b", "a"], source="grid")
    pinned = dict(repeat, combo_id="pin", source="pinned")
    kb.reuse_grid_ids([repeat, pinned])
    assert repeat["combo_id"] == "first"
    assert pinned["combo_id"] == "pin"
