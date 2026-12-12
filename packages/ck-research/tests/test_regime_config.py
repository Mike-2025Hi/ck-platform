"""Tests for regime catalog config loader."""
from __future__ import annotations

from pathlib import Path

import pytest

from ck_research.regime_config import (
    load_regime_catalog,
    resolve_regime_set,
)


def test_load_regime_catalog_default_set():
    repo = Path(__file__).resolve().parents[3]
    catalog = load_regime_catalog(repo)
    assert catalog["version"] == 1
    assert catalog["default_set"] == "ma20_breadth_v1"
    assert "ma20_breadth_v1" in catalog["sets"]


def test_resolve_regime_set_trend_lane():
    repo = Path(__file__).resolve().parents[3]
    spec = resolve_regime_set("trend", config_root=repo)
    assert spec.name == "ma20_breadth_v1"
    assert spec.type == "ma20_breadth"
    assert spec.threshold == 0.5
    assert spec.min_symbols == 50
    assert spec.labels["high"] == "breadth_high"
    assert spec.labels["low"] == "breadth_low"


def test_resolve_regime_set_override():
    repo = Path(__file__).resolve().parents[3]
    spec = resolve_regime_set("trend", config_root=repo, override="ma20_breadth_v1")
    assert spec.name == "ma20_breadth_v1"


def test_resolve_regime_set_unknown_raises():
    repo = Path(__file__).resolve().parents[3]
    with pytest.raises(ValueError, match="unknown regime set"):
        resolve_regime_set("trend", config_root=repo, override="nonexistent_set")
