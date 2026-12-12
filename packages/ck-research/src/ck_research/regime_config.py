"""Load pluggable regime set catalog from config/research/regimes.yaml."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ck_contracts.config_loader import load_yaml

from ck_research.lane import project_root


@dataclass(frozen=True)
class RegimeSetSpec:
    name: str
    version: int
    type: str
    threshold: float
    min_symbols: int
    labels: dict[str, str]
    description: str = ""


def load_regime_catalog(config_root: Path | None = None) -> dict:
    """Return parsed regimes.yaml payload."""
    root = config_root or project_root()
    path = root / "config" / "research" / "regimes.yaml"
    if not path.exists():
        raise FileNotFoundError(f"regime catalog missing: {path}")
    return load_yaml(path)


def _parse_regime_set(name: str, raw: dict, *, version: int) -> RegimeSetSpec:
    labels = raw.get("labels") or {}
    if "high" not in labels or "low" not in labels:
        raise ValueError(f"regime set {name!r} missing labels.high/low")
    return RegimeSetSpec(
        name=name,
        version=version,
        type=str(raw.get("type", "")),
        threshold=float(raw.get("threshold", 0.5)),
        min_symbols=int(raw.get("min_symbols", 50)),
        labels={"high": str(labels["high"]), "low": str(labels["low"])},
        description=str(raw.get("description", "")),
    )


def resolve_regime_set(
    lane_id: str,
    *,
    config_root: Path | None = None,
    override: str | None = None,
) -> RegimeSetSpec:
    """Resolve regime set from lane config or explicit override."""
    root = config_root or project_root()
    catalog = load_regime_catalog(root)
    sets = catalog.get("sets") or {}
    version = int(catalog.get("version", 1))

    set_name = override
    if set_name is None:
        lane_path = root / "config" / "research" / "lanes" / lane_id / "lane.yaml"
        lane_cfg = load_yaml(lane_path)
        regime_cfg = lane_cfg.get("regime_analysis") or {}
        set_name = regime_cfg.get("regime_set") or catalog.get("default_set")

    if not set_name or set_name not in sets:
        raise ValueError(f"unknown regime set: {set_name!r}")
    return _parse_regime_set(set_name, sets[set_name], version=version)


def lane_regime_analysis_enabled(lane_id: str, *, config_root: Path | None = None) -> bool:
    root = config_root or project_root()
    lane_path = root / "config" / "research" / "lanes" / lane_id / "lane.yaml"
    lane_cfg = load_yaml(lane_path)
    return bool((lane_cfg.get("regime_analysis") or {}).get("enabled", False))
