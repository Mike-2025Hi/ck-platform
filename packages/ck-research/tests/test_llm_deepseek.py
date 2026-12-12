"""Tests for DeepSeek LLM advisor (mocked — no network)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from ck_research.llm.advise import gather_combo_context, llm_advise_path, run_llm_advise
from ck_research.llm.deepseek import (
    DeepSeekAdvisor,
    LLMUnavailableError,
    load_llm_config,
)


def _make_run_dir(tmp_path: Path, *, combo_id: str = "c1") -> Path:
    run_dir = tmp_path / "ssd" / "backtest" / "lanes" / "trend" / "runs" / "run1"
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps({
            "lane_id": "trend",
            "window_start": "2024-01-02",
            "window_end": "2024-01-05",
        }),
        encoding="utf-8",
    )
    pd.DataFrame(
        [{
            "combo_id": combo_id,
            "strategy_id": "trend",
            "factors": ["adx_14", "momentum_20", "rsi_14"],
            "scoring_mode": "raw",
            "total_return": 0.12,
            "total_trades": 10,
            "is_sharpe": 1.1,
            "oos_sharpe": 0.8,
        }]
    ).to_parquet(run_dir / "results.parquet", index=False)
    return run_dir


def _mock_openai_response(payload: dict) -> MagicMock:
    message = MagicMock()
    message.content = json.dumps(payload)
    choice = MagicMock()
    choice.message = message
    response = MagicMock()
    response.choices = [choice]
    return response


def test_load_llm_config_missing_returns_off(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert load_llm_config(config_root=tmp_path) == {"provider": "off"}


def test_advise_sanitizes_add_factors():
    advisor = DeepSeekAdvisor(api_key="test-key")
    raw_response = {
        "weight_notes": [
            {"factor": "adx_14", "suggestion": "reduce", "reason": "weak IS"},
            {"factor": "unknown", "suggestion": "hold", "reason": "skip"},
        ],
        "add_factors": [
            {"factor": "rsi_14", "rationale": "momentum confirm", "priority": 1},
            {"factor": "fake_factor", "rationale": "bad", "priority": 2},
            {"factor": "adx_14", "rationale": "already in combo", "priority": 3},
        ],
        "avoid_patterns": ["long MA stacks"],
    }
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = _mock_openai_response(raw_response)

    context = {
        "lane_id": "trend",
        "combo_id": "c1",
        "factors": ["adx_14", "momentum_20"],
        "factor_pool": ["adx_14", "momentum_20", "rsi_14"],
    }

    with patch.object(advisor, "_get_client", return_value=mock_client):
        result = advisor.advise(context)

    assert len(result["weight_notes"]) == 1
    assert result["weight_notes"][0]["factor"] == "adx_14"
    assert len(result["add_factors"]) == 1
    assert result["add_factors"][0]["factor"] == "rsi_14"
    assert result["avoid_patterns"] == ["long MA stacks"]


def test_advise_coerces_string_list_response():
    advisor = DeepSeekAdvisor(api_key="test-key")
    raw_response = {
        "weight_notes": [
            "reduce adx_14: weak marginal contribution",
            "hold momentum_20: stable signal",
        ],
        "add_factors": [
            "rsi_14: momentum confirmation overlay",
            "fake_factor: should drop",
        ],
        "avoid_patterns": ["Avoid stacked trend factors in chop"],
    }
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = _mock_openai_response(raw_response)

    context = {
        "lane_id": "trend",
        "combo_id": "c1",
        "factors": ["adx_14", "momentum_20"],
        "factor_pool": ["adx_14", "momentum_20", "rsi_14"],
    }

    with patch.object(advisor, "_get_client", return_value=mock_client):
        result = advisor.advise(context)

    assert len(result["weight_notes"]) == 2
    assert result["weight_notes"][0]["suggestion"] == "reduce"
    assert len(result["add_factors"]) == 1
    assert result["add_factors"][0]["factor"] == "rsi_14"
    assert result["avoid_patterns"] == ["Avoid stacked trend factors in chop"]


def test_advise_raises_without_api_key(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    advisor = DeepSeekAdvisor(api_key="")
    with pytest.raises(LLMUnavailableError):
        advisor.advise({"lane_id": "trend", "factors": [], "factor_pool": []})


def test_run_llm_advise_provider_off(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    _make_run_dir(tmp_path)

    config_root = tmp_path / "repo"
    (config_root / "config" / "research").mkdir(parents=True)
    (config_root / "config" / "storage.yaml").write_text("{}", encoding="utf-8")
    (config_root / "config" / "research" / "llm.yaml").write_text(
        "provider: off\n",
        encoding="utf-8",
    )
    lane_dir = config_root / "config" / "research" / "lanes" / "trend"
    lane_dir.mkdir(parents=True)
    (lane_dir / "lane.yaml").write_text("lane_id: trend\n", encoding="utf-8")

    code = run_llm_advise("trend", "run1", "c1", config_root=config_root)
    assert code == 0

    out = json.loads(llm_advise_path("c1").read_text(encoding="utf-8"))
    assert out["provider"] == "off"
    assert out["weight_notes"] == []
    assert out["add_factors"] == []
    assert out["avoid_patterns"] == []


def test_run_llm_advise_mocked_deepseek(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    _make_run_dir(tmp_path)

    config_root = tmp_path / "repo"
    (config_root / "config" / "research").mkdir(parents=True)
    (config_root / "config" / "storage.yaml").write_text("{}", encoding="utf-8")
    (config_root / "config" / "research" / "llm.yaml").write_text(
        "provider: deepseek\ndeepseek:\n  max_retries: 1\n",
        encoding="utf-8",
    )
    lane_dir = config_root / "config" / "research" / "lanes" / "trend"
    lane_dir.mkdir(parents=True)
    (lane_dir / "lane.yaml").write_text("lane_id: trend\n", encoding="utf-8")

    mock_advise = {
        "weight_notes": [],
        "add_factors": [{"factor": "vol_ratio_5", "rationale": "volume", "priority": 1}],
        "avoid_patterns": [],
    }

    with patch.object(DeepSeekAdvisor, "advise", return_value=mock_advise):
        code = run_llm_advise("trend", "run1", "c1", config_root=config_root)

    assert code == 0
    out = json.loads(llm_advise_path("c1").read_text(encoding="utf-8"))
    assert out["add_factors"][0]["factor"] == "vol_ratio_5"


def test_gather_combo_context_includes_ic_and_marginal(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    run_dir = _make_run_dir(tmp_path)
    analysis_dir = run_dir / "analysis"
    analysis_dir.mkdir()
    (analysis_dir / "ic_c1.json").write_text(
        json.dumps({"ic_mean": 0.05, "ic_ir": 0.3, "quintile_spread": 0.01, "n_days": 20}),
        encoding="utf-8",
    )
    (analysis_dir / "marginal_c1.json").write_text(
        json.dumps({"baseline_sharpe": 1.0, "contributions": [{"factor": "adx_14", "delta_sharpe": 0.1}]}),
        encoding="utf-8",
    )

    config_root = tmp_path / "repo"
    (config_root / "config").mkdir(parents=True)
    (config_root / "config" / "storage.yaml").write_text("{}", encoding="utf-8")
    lane_dir = config_root / "config" / "research" / "lanes" / "trend"
    lane_dir.mkdir(parents=True)
    (lane_dir / "lane.yaml").write_text("lane_id: trend\n", encoding="utf-8")

    ctx = gather_combo_context("trend", "run1", "c1", config_root=config_root)
    assert ctx["ic"]["ic_mean"] == 0.05
    assert ctx["marginal"]["baseline_sharpe"] == 1.0
    assert "rsi_14" in ctx["factor_pool"]


@pytest.mark.skipif(not os.getenv("DEEPSEEK_API_KEY"), reason="DEEPSEEK_API_KEY not set")
def test_advise_integration_live():
    advisor = DeepSeekAdvisor()
    context = {
        "lane_id": "trend",
        "combo_id": "live-test",
        "factors": ["adx_14", "momentum_20"],
        "scoring_mode": "raw",
        "metrics": {"is_sharpe": 0.5, "oos_sharpe": 0.3},
        "factor_pool": ["adx_14", "momentum_20", "rsi_14"],
    }
    result = advisor.advise(context)
    assert "weight_notes" in result
    assert "add_factors" in result
    assert "avoid_patterns" in result
