"""Valuation backfill tests."""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
from click.testing import CliRunner

from ck_data.__main__ import main
from ck_data.valuation_backfill import (
    load_progress,
    progress_path,
    resolve_symbols,
    rows_to_df,
    run_valuation_backfill,
    save_progress,
)
from ck_data.warehouse import Warehouse


@pytest.fixture
def storage_env(monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp / "runtime"))
    (tmp / "ssd").mkdir()
    (tmp / "runtime").mkdir()
    yield tmp
    shutil.rmtree(tmp)


def test_rows_to_df_parses_pe_pb_ps():
    rows = [["2024-01-02", "10.5", "12.3", "1.1", "2.2"]]
    df = rows_to_df("600519.SH", rows)
    assert len(df) == 1
    assert df.iloc[0]["symbol"] == "600519.SH"
    assert df.iloc[0]["pe_ttm"] == pytest.approx(12.3)


def test_progress_roundtrip(storage_env, monkeypatch):
    monkeypatch.setenv("CK_LOCAL_ROOT", str(storage_env / "runtime"))
    save_progress({"status": "running", "done": ["600519.SH"]})
    loaded = load_progress()
    assert loaded["status"] == "running"
    assert progress_path().exists()


def test_resolve_symbols_missing_when_no_valuation(storage_env, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(storage_env / "ssd"))
    wh = Warehouse(root_dir=storage_env / "ssd" / "warehouse")
    df = pd.DataFrame([
        {"date": "2024-01-15", "symbol": "600519.SH", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1},
    ])
    wh.save_daily(df)
    missing = resolve_symbols(wh, "2024-01-01", end="2024-06-30", resume=False, force=False, limit=0)
    assert "600519.SH" in missing


def test_run_valuation_backfill_no_pending(storage_env, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(storage_env / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(storage_env / "runtime"))
    (storage_env / "ssd").mkdir(parents=True, exist_ok=True)

    wh = Warehouse(root_dir=storage_env / "ssd" / "warehouse")
    df = pd.DataFrame([
        {
            "date": "2024-06-01",
            "symbol": "600519.SH",
            "close": 100,
            "pe_ttm": 10,
            "pb_mrq": 1,
            "ps_ttm": 2,
        },
    ] * 250)
    wh.save_valuation(df)
    wh.save_daily(pd.DataFrame([
        {"date": "2024-01-15", "symbol": "600519.SH", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1},
    ]))

    with patch("ck_data.valuation_backfill.resolve_symbols", return_value=[]) as mock_resolve:
        code = run_valuation_backfill(start="2024-01-01", end="2024-06-30")
    mock_resolve.assert_called_once()
    assert mock_resolve.call_args.kwargs["end"] == "2024-06-30"
    assert code == 0
    prog = json.loads((storage_env / "runtime" / "cache" / "valuation_fetch_progress.json").read_text())
    assert prog["status"] == "done"


def test_valuation_cli_accepts_missing_end(storage_env, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(storage_env / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(storage_env / "runtime"))
    (storage_env / "ssd").mkdir(parents=True, exist_ok=True)

    with patch("ck_data.__main__.run_valuation_backfill", return_value=0) as mock_run:
        runner = CliRunner()
        result = runner.invoke(
            main,
            ["backfill", "--domain", "valuation", "--start", "2020-01-01", "--resume"],
        )

    assert result.exit_code == 0, result.output
    mock_run.assert_called_once_with(
        start="2020-01-01",
        end=None,
        resume=True,
        force=False,
        limit=0,
    )
