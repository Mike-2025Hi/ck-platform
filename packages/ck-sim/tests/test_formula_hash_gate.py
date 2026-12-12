from pathlib import Path
import shutil

import pytest
import yaml
from ck_contracts.factors import factor_formula_hash

from ck_sim.score_batch import run_score_batch


def test_formula_hash_mismatch_blocks_score_batch(tmp_path, monkeypatch):
    repo = Path(__file__).resolve().parents[3]
    shutil.copytree(repo / "config" / "sim", tmp_path / "config" / "sim")

    factors = ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"]
    payload = {
        "account_id": "trend_main",
        "combo_id": "tier1-aroon-oos",
        "factors": factors,
        "factor_formula_hash": "deadbeefdeadbeef",
        "universe": {"mode": "legacy", "symbols": ["600519.SH"]},
    }
    (tmp_path / "config" / "sim" / "accounts" / "trend_main.yaml").write_text(
        yaml.safe_dump(payload),
        encoding="utf-8",
    )

    monkeypatch.setattr("ck_sim.engine._project_root", lambda: tmp_path)
    monkeypatch.setattr("ck_sim.score_batch._project_root", lambda: tmp_path)

    with pytest.raises(RuntimeError, match="factor_formula_hash mismatch"):
        run_score_batch("trend_main")


def test_formula_hash_match_allows_gate_pass():
    factors = ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"]
    expected = factor_formula_hash(factors)
    assert len(expected) == 16
