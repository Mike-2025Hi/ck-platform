import gzip
import json
import shutil
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from ck_research.enrich import enrich_run, resolve_selection_window
from ck_research.lane import LaneContext


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    (tmp_path / "ssd").mkdir()
    (tmp_path / "runtime").mkdir()
    yield tmp_path


def _write_combo_detail(details_dir: Path, combo_id: str, trades: list[dict]) -> None:
    details_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "combo_id": combo_id,
        "strategy_id": "trend",
        "factors": ["momentum_20"],
        "metrics": {"total_return": 0.01, "total_trades": len(trades)},
        "trades": trades,
    }
    with gzip.open(details_dir / f"{combo_id}.json.gz", "wt", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)


def _make_run_dir(
    env: Path,
    *,
    run_id: str = "2024-06-01T10_00_e2e_final",
    manifest: dict | None = None,
    trades: list[dict] | None = None,
) -> Path:
    run_dir = env / "ssd" / "backtest" / "lanes" / "trend" / "runs" / run_id
    run_dir.mkdir(parents=True)

    default_trades = [
        {
            "date": "2024-01-02",
            "symbol": "AAA",
            "side": "buy",
            "quantity": 100,
            "price": 50.0,
            "commission": 0.0,
        },
        {
            "date": "2024-01-03",
            "symbol": "AAA",
            "side": "sell",
            "quantity": 100,
            "price": 52.0,
            "commission": 0.0,
        },
        {
            "date": "2024-01-04",
            "symbol": "AAA",
            "side": "buy",
            "quantity": 100,
            "price": 50.0,
            "commission": 0.0,
        },
        {
            "date": "2024-01-05",
            "symbol": "AAA",
            "side": "sell",
            "quantity": 100,
            "price": 55.0,
            "commission": 0.0,
        },
    ]
    trade_rows = trades if trades is not None else default_trades

    default_manifest = {
        "lane_id": "trend",
        "mode": "e2e_final",
        "window_start": "2024-01-02",
        "window_end": "2024-01-05",
        "selection_window": {
            "train_start": "2024-01-02",
            "train_end": "2024-01-03",
            "oos_start": "2024-01-04",
            "oos_end": "2024-01-05",
        },
        "n_combos": 1,
        "validation_status": "pending",
    }
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest or default_manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    pd.DataFrame(
        [
            {
                "combo_id": "c1",
                "strategy_id": "trend",
                "factors": ["momentum_20"],
                "window_start": "2024-01-02",
                "window_end": "2024-01-05",
                "total_return": 0.01,
                "total_trades": len(trade_rows),
            }
        ]
    ).to_parquet(run_dir / "results.parquet", index=False)

    _write_combo_detail(run_dir / "details", "c1", trade_rows)
    return run_dir


def test_enrich_adds_full_and_is_oos_columns(env):
    repo = Path(__file__).resolve().parents[3]
    run_id = "2024-06-01T10_00_e2e_final"
    run_dir = _make_run_dir(env, run_id=run_id)

    assert enrich_run("trend", run_id, config_root=repo) == 0

    out = pd.read_parquet(run_dir / "results.parquet")
    for col in (
        "sharpe",
        "ann_return",
        "max_dd",
        "is_sharpe",
        "is_ann_return",
        "is_max_dd",
        "oos_sharpe",
        "oos_ann_return",
        "oos_max_dd",
    ):
        assert col in out.columns, f"missing column {col}"
    assert out.loc[0, "is_ann_return"] != out.loc[0, "oos_ann_return"]
    assert not (run_dir / "results.parquet.tmp").exists()


def test_resolve_selection_window_from_grid_yaml(env, tmp_path):
    repo = Path(__file__).resolve().parents[3]
    lane_dir = tmp_path / "config" / "research" / "lanes" / "trend"
    lane_dir.mkdir(parents=True)
    shutil.copytree(repo / "config" / "research" / "lanes" / "trend", lane_dir, dirs_exist_ok=True)

    lane = LaneContext.from_config("trend", config_root=tmp_path)
    manifest = {"window_start": "2025-01-01", "window_end": "2026-06-12", "mode": "e2e_final"}

    sel = resolve_selection_window(lane, manifest, config_root=tmp_path)

    assert sel["train_start"] == "2020-01-01"
    assert sel["train_end"] == "2024-12-31"
    assert sel["oos_start"] == "2025-01-01"
    assert sel["oos_end"] == "2026-06-12"


def test_enrich_reeval_oos_when_train_only(env):
    repo = Path(__file__).resolve().parents[3]
    run_id = "2024-06-01T10_00_train_only"
    manifest = {
        "lane_id": "trend",
        "mode": "e2e_final",
        "window_start": "2024-01-02",
        "window_end": "2024-01-03",
        "selection_window": {
            "train_start": "2024-01-02",
            "train_end": "2024-01-03",
            "oos_start": "2024-01-04",
            "oos_end": "2024-01-05",
        },
        "n_combos": 1,
        "validation_status": "pending",
        "combos": [
            {
                "combo_id": "c1",
                "strategy_id": "trend",
                "factors": ["momentum_20"],
                "scoring_mode": "raw",
            }
        ],
    }
    run_dir = _make_run_dir(env, run_id=run_id, manifest=manifest)

    def _fake_oos_eval(*_args, **_kwargs):
        return {
            "c1": {
                "oos_sharpe": 1.23,
                "oos_ann_return": 0.15,
                "oos_max_dd": -0.08,
            }
        }

    with patch("ck_research.enrich._evaluate_oos_metrics", side_effect=_fake_oos_eval):
        assert enrich_run("trend", run_id, config_root=repo) == 0

    out = pd.read_parquet(run_dir / "results.parquet")
    assert out.loc[0, "oos_sharpe"] == 1.23
    assert out.loc[0, "oos_ann_return"] == 0.15
    assert out.loc[0, "oos_max_dd"] == -0.08
