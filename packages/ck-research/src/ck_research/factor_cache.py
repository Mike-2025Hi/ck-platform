"""Factor cache path versioning (R-08)."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from ck_contracts.factors import factor_formula_hash
from ck_contracts.paths import StoragePaths


def lane_factors_dir(lane_id: str, paths: StoragePaths | None = None) -> Path:
    storage = paths or StoragePaths.from_env()
    return storage.backtest_root / "lanes" / lane_id / "factors"


def factor_cache_dir(
    lane_id: str,
    *,
    warehouse_snapshot_id: str,
    factor_params: dict,
    paths: StoragePaths | None = None,
) -> Path:
    """Versioned cache dir keyed by warehouse snapshot + factor params digest."""
    storage = paths or StoragePaths.from_env()
    digest = hashlib.sha256(json.dumps(factor_params, sort_keys=True).encode()).hexdigest()[:12]
    return (
        storage.local_root
        / "research"
        / "lanes"
        / lane_id
        / "cache"
        / warehouse_snapshot_id
        / digest
    )


def cache_key(*, warehouse_snapshot_id: str, factor_names: list[str]) -> str:
    raw = f"{warehouse_snapshot_id}:{factor_formula_hash(factor_names)}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def manifest_path(lane_id: str, paths: StoragePaths | None = None) -> Path:
    return lane_factors_dir(lane_id, paths) / "manifest.json"


def matrix_path(lane_id: str, paths: StoragePaths | None = None) -> Path:
    return lane_factors_dir(lane_id, paths) / "matrix.parquet"


def read_manifest(lane_id: str, paths: StoragePaths | None = None) -> dict | None:
    path = manifest_path(lane_id, paths)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def write_manifest(lane_id: str, payload: dict, paths: StoragePaths | None = None) -> Path:
    out_dir = lane_factors_dir(lane_id, paths)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = manifest_path(lane_id, paths)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_matrix(lane_id: str, paths: StoragePaths | None = None) -> pd.DataFrame | None:
    path = matrix_path(lane_id, paths)
    if not path.exists():
        return None
    return pd.read_parquet(path)


def save_matrix(lane_id: str, frame: pd.DataFrame, paths: StoragePaths | None = None) -> Path:
    out_dir = lane_factors_dir(lane_id, paths)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = matrix_path(lane_id, paths)
    frame.to_parquet(path, index=False)
    return path


def manifest_matches(
    manifest: dict | None,
    *,
    warehouse_snapshot_id: str,
    factor_names: list[str],
) -> bool:
    if not manifest:
        return False
    if manifest.get("warehouse_snapshot_id") != warehouse_snapshot_id:
        return False
    if manifest.get("factor_formula_hash") != factor_formula_hash(factor_names):
        return False
    cached = set(manifest.get("factors", []))
    return all(name in cached for name in factor_names)


def cache_hit(
    lane_id: str,
    factor_names: list[str],
    warehouse_snapshot_id: str,
    paths: StoragePaths | None = None,
) -> bool:
    manifest = read_manifest(lane_id, paths)
    if not manifest_matches(manifest, warehouse_snapshot_id=warehouse_snapshot_id, factor_names=factor_names):
        return False
    return matrix_path(lane_id, paths).exists()


def read_factor_matrix(
    lane_id: str,
    factor_names: list[str],
    price_data: pd.DataFrame,
    paths: StoragePaths | None = None,
) -> pd.DataFrame | None:
    """Load cached wide matrix and return pivot aligned to compute_factors output."""
    matrix = load_matrix(lane_id, paths)
    if matrix is None or matrix.empty:
        return None

    panel = price_data.copy()
    panel["date"] = pd.to_datetime(panel["date"])
    symbols = set(panel["symbol"].unique())
    dates = set(panel["date"].unique())

    work = matrix.copy()
    work["date"] = pd.to_datetime(work["date"])
    work = work[work["symbol"].isin(symbols) & work["date"].isin(dates)]

    available = [name for name in factor_names if name in work.columns]
    if not available:
        return None

    subset = work[["date", "symbol", *available]].copy()
    return subset.set_index(["date", "symbol"])[available]


def write_materialized_cache(
    lane_id: str,
    matrix: pd.DataFrame,
    *,
    factor_names: list[str],
    warehouse_snapshot_id: str,
    window_start: str,
    window_end: str,
    paths: StoragePaths | None = None,
) -> Path:
    """Persist matrix + manifest sidecar."""
    save_matrix(lane_id, matrix, paths=paths)
    payload = {
        "lane_id": lane_id,
        "warehouse_snapshot_id": warehouse_snapshot_id,
        "factor_formula_hash": factor_formula_hash(factor_names),
        "cache_key": cache_key(
            warehouse_snapshot_id=warehouse_snapshot_id,
            factor_names=factor_names,
        ),
        "factors": sorted(factor_names),
        "window_start": window_start,
        "window_end": window_end,
        "written_at": datetime.now(timezone.utc).isoformat(),
    }
    return write_manifest(lane_id, payload, paths=paths)
