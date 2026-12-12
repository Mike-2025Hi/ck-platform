import json
import shutil
import tempfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from ck_research.grid_seed import grid_seed_combos
from ck_research.kb import FactorKB
from ck_research.runner import run_grid_baseline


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


def _price_frame():
    rows = []
    for i in range(40):
        rows.append({
            "date": f"2024-01-{i % 28 + 1:02d}",
            "symbol": "600519.SH",
            "open": 100 + i,
            "high": 101 + i,
            "low": 99 + i,
            "close": 100 + i,
            "volume": 1e6,
            "amount": 1e8,
            "_limit_status": "normal",
            "_is_st": False,
            "_is_corrupt": False,
        })
        rows.append({
            "date": f"2024-01-{i % 28 + 1:02d}",
            "symbol": "000001.SZ",
            "open": 50 + i * 0.5,
            "high": 51 + i * 0.5,
            "low": 49 + i * 0.5,
            "close": 50 + i * 0.5,
            "volume": 1e6,
            "amount": 1e8,
            "_limit_status": "normal",
            "_is_st": False,
            "_is_corrupt": False,
        })
    return pd.DataFrame(rows)


def test_pinned_combo_always_in_seed_list():
    pinned = [{
        "combo_id": "tier1-aroon-oos",
        "factors": ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"],
        "scoring_mode": "percentile",
    }]
    pool = ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator", "momentum_20"]
    combos = grid_seed_combos(
        "trend",
        pool,
        min_factors=2,
        max_factors=2,
        max_combos=3,
        pinned_combos=pinned,
    )
    ids = [c["combo_id"] for c in combos]
    assert "tier1-aroon-oos" in ids
    pinned_combo = next(c for c in combos if c["combo_id"] == "tier1-aroon-oos")
    assert pinned_combo["scoring_mode"] == "percentile"


def test_grid_baseline_writes_kb(env):
    repo = Path(__file__).resolve().parents[3]
    with patch("ck_research.runner._load_price_data", return_value=(_price_frame(), None)):
        code = run_grid_baseline("trend", config_root=repo)
    assert code == 0

    kb_path = Path(env) / "runtime" / "research" / "lanes" / "trend" / "kb.parquet"
    assert kb_path.exists()
    kb = FactorKB(kb_path)
    df = kb.get_all()
    assert not df.empty
    assert (df["strategy_id"] == "trend").all()
    assert "tier1-aroon-oos" in set(df["combo_id"])

    runs_root = Path(env) / "ssd" / "backtest" / "lanes" / "trend" / "runs"
    latest = runs_root / "latest"
    assert latest.exists()
    manifest = json.loads((runs_root / latest.readlink() / "manifest.json").read_text())
    assert "combos" in manifest
    tier1 = next(c for c in manifest["combos"] if c["combo_id"] == "tier1-aroon-oos")
    assert tier1["scoring_mode"] == "percentile"
