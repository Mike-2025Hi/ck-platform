import json
import shutil
import tempfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from ck_research.deep_dive import run_deep_dive, run_deep_dive_batch, seed_deep_dive_combo
from ck_research.kb import FactorKB


@pytest.fixture
def env(monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp / "runtime"))
    (tmp / "ssd").mkdir()
    (tmp / "runtime").mkdir()
    refresh = tmp / "runtime" / "ingest" / "last_refresh.json"
    refresh.parent.mkdir(parents=True)
    refresh.write_text(
        json.dumps({
            "last_success_date": (date.today() - timedelta(days=1)).isoformat(),
            "status": "success",
        }),
        encoding="utf-8",
    )
    yield tmp
    shutil.rmtree(tmp)


def _price_frame() -> pd.DataFrame:
    rows = []
    for i in range(60):
        day = f"2024-01-{i % 28 + 1:02d}"
        rows.append({
            "date": day,
            "symbol": "600519.SH",
            "open": 100 + i * 0.1,
            "high": 101 + i * 0.1,
            "low": 99 + i * 0.1,
            "close": 100 + i * 0.1,
            "volume": 1e6 + i * 1000,
            "amount": 1e8,
            "_limit_status": "normal",
            "_is_st": False,
            "_is_corrupt": False,
        })
        rows.append({
            "date": day,
            "symbol": "000001.SZ",
            "open": 50 + i * 0.05,
            "high": 51 + i * 0.05,
            "low": 49 + i * 0.05,
            "close": 50 + i * 0.05,
            "volume": 2e6 + i * 500,
            "amount": 5e7,
            "_limit_status": "normal",
            "_is_st": False,
            "_is_corrupt": False,
        })
    return pd.DataFrame(rows)


def test_seed_deep_dive_combo_adds_factor():
    base = {
        "combo_id": "tier1-aroon-oos",
        "strategy_id": "trend",
        "factors": ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"],
        "scoring_mode": "percentile",
    }
    combo = seed_deep_dive_combo(base, "rsi_14")
    assert combo["source"] == "deep_dive"
    assert "rsi_14" in combo["factors"]
    assert len(combo["factors"]) == 5
    assert combo["base_combo_id"] == "tier1-aroon-oos"


def test_run_deep_dive_evaluates_and_appends_kb(env):
    repo = Path(__file__).resolve().parents[3]
    kb_path = Path(env) / "runtime" / "research" / "lanes" / "trend" / "kb.parquet"
    kb_path.parent.mkdir(parents=True, exist_ok=True)
    kb = FactorKB(kb_path)
    kb.add_combos([{
        "combo_id": "tier1-aroon-oos",
        "strategy_id": "trend",
        "factors": ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"],
        "source": "pinned",
    }])

    with patch("ck_research.deep_dive._load_price_data", return_value=(_price_frame(), None)):
        code = run_deep_dive(
            "trend",
            base_combo_id="tier1-aroon-oos",
            add_factor="rsi_14",
            config_root=repo,
        )
    assert code == 0

    df = kb.get_all()
    deep = df[df["source"] == "deep_dive"]
    assert len(deep) == 1
    factors = kb._normalize_factors(deep.iloc[0]["factors"])
    assert "rsi_14" in factors
    assert len(factors) == 5


def test_run_deep_dive_batch_evaluates_and_appends_kb(env):
    repo = Path(__file__).resolve().parents[3]
    kb_path = Path(env) / "runtime" / "research" / "lanes" / "trend" / "kb.parquet"
    kb_path.parent.mkdir(parents=True, exist_ok=True)
    kb = FactorKB(kb_path)
    kb.add_combos([{
        "combo_id": "tier1-aroon-oos",
        "strategy_id": "trend",
        "factors": ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"],
        "source": "pinned",
    }])

    with patch("ck_research.deep_dive._load_price_data", return_value=(_price_frame(), None)):
        code = run_deep_dive_batch(
            "trend",
            base_combo_id="tier1-aroon-oos",
            add_factors=["rsi_14", "momentum_20"],
            config_root=repo,
        )
    assert code == 0

    df = kb.get_all()
    deep = df[df["source"] == "deep_dive"]
    assert len(deep) == 2
    added = set()
    for _, row in deep.iterrows():
        factors = kb._normalize_factors(row["factors"])
        added.update(factors)
        assert len(factors) == 5
    assert "rsi_14" in added
    assert "momentum_20" in added
