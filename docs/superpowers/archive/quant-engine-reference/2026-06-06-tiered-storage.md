# Tiered Storage (Local Hot + SSD Cold) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Split quant-engine data across local disk (daily hot path) and SSD (minute lines, backtest runs, analysis, pre-2020 archive) with centralized `StoragePaths` config, import scripts, and manual purge CLI.

**Architecture:** Add `StorageConfig` + `StoragePaths` in `quant_engine/data/paths.py`; extend `Warehouse` with separate `minute_root` and `load_daily_extended()`; migrate `ResultStore`/factor outputs to SSD paths; provide `init_storage` + xianyu import scripts; Web/CLI read via `get_storage_paths()`.

**Tech Stack:** Python 3.11+, Pydantic settings, pandas/pyarrow, click CLI, FastAPI (existing web), pytest, zipfile/csv.

**Spec:** `docs/superpowers/specs/2026-06-06-tiered-storage-design.md`

---

## File Map

| File | Responsibility |
|------|----------------|
| `quant_engine/data/paths.py` | **Create** — `StoragePaths`, `StorageUnavailableError`, `get_storage_paths()` |
| `quant_engine/config.py` | **Modify** — add `StorageConfig`, wire into `AppConfig` |
| `config/settings.yaml` | **Modify** — add `storage` block |
| `.env.example` | **Modify** — `QUANT_SSD_ROOT` etc. |
| `quant_engine/data/warehouse.py` | **Modify** — dual root, `load_daily_extended` |
| `quant_engine/auto_research/store.py` | **Modify** — default SSD backtest root, `latest_run.json` cache |
| `quant_engine/auto_research/orchestrator.py` | **Modify** — use `load_daily_extended`, SSD guard on save |
| `quant_engine/data/minute_source.py` | **Modify** — pass `StoragePaths` to Warehouse |
| `quant_engine/__main__.py` | **Modify** — `storage purge` group; fix kb vs store paths |
| `quant_engine/web/server.py` | **Modify** — SSD-aware auto-research API |
| `scripts/init_storage.py` | **Create** — SSD dir tree + symlinks |
| `scripts/import_xianyu_minute.py` | **Create** — 15min zip → parquet |
| `scripts/import_xianyu_daily_archive.py` | **Create** — pre-2020 CSV → parquet |
| `scripts/run_factor_analysis.py` | **Modify** — default output to SSD |
| `tests/test_storage_paths.py` | **Create** |
| `tests/test_warehouse_dual_root.py` | **Create** |
| `tests/test_load_daily_extended.py` | **Create** |
| `tests/test_result_store_ssd.py` | **Create** |
| `tests/test_storage_purge.py` | **Create** |

---

### Task 1: StorageConfig + StoragePaths

**Files:**
- Create: `quant_engine/data/paths.py`
- Modify: `quant_engine/config.py`
- Modify: `config/settings.yaml`
- Modify: `.env.example`
- Test: `tests/test_storage_paths.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_storage_paths.py
import os
from pathlib import Path

import pytest


def test_storage_paths_resolves_ssd_and_local(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANT_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("QUANT_LOCAL_ROOT", "data")

    # Reset config singleton
    import quant_engine.config as cfg_mod
    cfg_mod._config = None

    from quant_engine.data.paths import get_storage_paths

    paths = get_storage_paths()
    assert paths.ssd_root == tmp_path / "ssd"
    assert paths.minute_root == tmp_path / "ssd" / "warehouse" / "minute"
    assert paths.backtest_root == tmp_path / "ssd" / "backtest"
    assert paths.kb_path.name == "kb.parquet"
    assert "auto_research" in str(paths.kb_path)


def test_ssd_available_false_when_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANT_SSD_ROOT", str(tmp_path / "missing"))
    import quant_engine.config as cfg_mod
    cfg_mod._config = None

    from quant_engine.data.paths import get_storage_paths

    paths = get_storage_paths()
    assert paths.ssd_available() is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_storage_paths.py -v`  
Expected: FAIL (`ModuleNotFoundError` or `StorageConfig` missing)

- [ ] **Step 3: Implement StorageConfig and StoragePaths**

Add to `quant_engine/config.py`:

```python
class StorageConfig(BaseModel):
    ssd_root: str = "/Volumes/OWC4T/quant-data"
    local_root: str = "data"
    require_ssd: bool = False
```

Add field to `AppConfig`:

```python
storage: StorageConfig = Field(default_factory=StorageConfig)
```

Create `quant_engine/data/paths.py`:

```python
"""Central storage path resolution — local hot vs SSD cold."""
from __future__ import annotations

from pathlib import Path

from quant_engine.config import PROJECT_ROOT, get_config


class StorageUnavailableError(RuntimeError):
    """Raised when SSD-backed storage is required but not mounted."""


class StoragePaths:
    def __init__(self, ssd_root: str | Path, local_root: str | Path, *, require_ssd: bool = False):
        self.ssd_root = Path(ssd_root)
        self.local_root = (PROJECT_ROOT / local_root) if not Path(local_root).is_absolute() else Path(local_root)
        self.require_ssd = require_ssd

    def _require_ssd(self) -> None:
        if self.require_ssd and not self.ssd_available():
            raise StorageUnavailableError(
                f"SSD storage required but not available at {self.ssd_root}"
            )

    def ssd_available(self) -> bool:
        return self.ssd_root.exists() and os.access(self.ssd_root, os.W_OK)

    @property
    def daily_root(self) -> Path:
        return self.local_root / "warehouse"

    @property
    def minute_root(self) -> Path:
        self._require_ssd()
        return self.ssd_root / "warehouse" / "minute"

    @property
    def archive_daily_root(self) -> Path:
        self._require_ssd()
        return self.ssd_root / "warehouse" / "archive" / "daily_pre2020"

    @property
    def backtest_root(self) -> Path:
        self._require_ssd()
        return self.ssd_root / "backtest"

    @property
    def analysis_root(self) -> Path:
        self._require_ssd()
        return self.ssd_root / "analysis"

    @property
    def qlib_root(self) -> Path:
        self._require_ssd()
        return self.ssd_root / "qlib"

    @property
    def kb_path(self) -> Path:
        return self.local_root / "auto_research" / "kb.parquet"

    @property
    def kb_dir(self) -> Path:
        return self.local_root / "auto_research"

    @property
    def latest_run_cache(self) -> Path:
        return self.local_root / "cache" / "latest_run.json"

    @property
    def meta_path(self) -> Path:
        return self.ssd_root / "meta" / "storage_manifest.json"


_paths: StoragePaths | None = None


def get_storage_paths() -> StoragePaths:
    global _paths
    if _paths is not None:
        return _paths
    import os
    cfg = get_config()
    ssd = os.getenv("QUANT_SSD_ROOT", cfg.storage.ssd_root)
    local = os.getenv("QUANT_LOCAL_ROOT", cfg.storage.local_root)
    require = os.getenv("QUANT_REQUIRE_SSD", str(cfg.storage.require_ssd)).lower() in ("1", "true", "yes")
    _paths = StoragePaths(ssd, local, require_ssd=require)
    return _paths
```

Add `import os` at top of paths.py.

Append to `config/settings.yaml`:

```yaml
storage:
  ssd_root: "/Volumes/OWC4T/quant-data"
  local_root: "data"
  require_ssd: false
```

Append to `.env.example`:

```bash
QUANT_SSD_ROOT=/Volumes/OWC4T/quant-data
QUANT_LOCAL_ROOT=data
QUANT_REQUIRE_SSD=false
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_storage_paths.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add quant_engine/data/paths.py quant_engine/config.py config/settings.yaml .env.example tests/test_storage_paths.py
git commit -m "feat: add StoragePaths for tiered local/SSD storage"
```

---

### Task 2: Warehouse dual root + load_daily_extended

**Files:**
- Modify: `quant_engine/data/warehouse.py`
- Create: `tests/test_warehouse_dual_root.py`
- Create: `tests/test_load_daily_extended.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_warehouse_dual_root.py
import pandas as pd
import tempfile
import shutil
from pathlib import Path
from quant_engine.data.paths import StoragePaths
from quant_engine.data.warehouse import Warehouse


def test_minute_saved_under_minute_root_not_daily_root():
    local = Path(tempfile.mkdtemp())
    ssd = Path(tempfile.mkdtemp())
    try:
        paths = StoragePaths(ssd, local)
        w = Warehouse(paths=paths)
        df = pd.DataFrame([{
            "date": "2026-05-01", "time": "09:35:00", "symbol": "600519.SH",
            "open": 1.0, "high": 1.1, "low": 0.9, "close": 1.05,
            "volume": 1000, "amount": 1050.0,
        }])
        w.save_minute(df, "600519.SH", "15")
        minute_file = ssd / "warehouse" / "minute" / "15" / "600519.SH" / "2026-05.parquet"
        assert minute_file.exists()
        assert not (local / "warehouse" / "minute").exists()
        loaded = w.load_minute("600519.SH", "15", "2026-05-01", "2026-05-01")
        assert len(loaded) == 1
    finally:
        shutil.rmtree(local)
        shutil.rmtree(ssd)
```

```python
# tests/test_load_daily_extended.py
import pandas as pd
import tempfile
import shutil
from pathlib import Path
from quant_engine.data.paths import StoragePaths
from quant_engine.data.warehouse import Warehouse


def test_load_daily_extended_merges_archive_and_local():
    local = Path(tempfile.mkdtemp())
    ssd = Path(tempfile.mkdtemp())
    try:
        paths = StoragePaths(ssd, local)
        w = Warehouse(paths=paths)

        # archive pre-2020
        archive_dir = ssd / "warehouse" / "archive" / "daily_pre2020" / "2019"
        archive_dir.mkdir(parents=True)
        pd.DataFrame([{
            "date": "2019-12-31", "symbol": "600519.SH",
            "open": 900, "high": 910, "low": 890, "close": 905,
            "volume": 1, "amount": 1.0,
        }]).to_parquet(archive_dir / "12.parquet", index=False)

        # local 2020+
        w.save_daily(pd.DataFrame([{
            "date": "2020-01-02", "symbol": "600519.SH",
            "open": 1000, "high": 1010, "low": 990, "close": 1005,
            "volume": 2, "amount": 2.0,
        }]))

        df = w.load_daily_extended(["600519.SH"], "2019-01-01", "2020-01-31")
        assert len(df) == 2
        assert set(pd.to_datetime(df["date"]).dt.year) == {2019, 2020}
    finally:
        shutil.rmtree(local)
        shutil.rmtree(ssd)
```

- [ ] **Step 2: Run tests — expect FAIL**

Run: `pytest tests/test_warehouse_dual_root.py tests/test_load_daily_extended.py -v`

- [ ] **Step 3: Implement Warehouse changes**

In `quant_engine/data/warehouse.py`:

1. Import `StoragePaths`, `get_storage_paths` from `quant_engine.data.paths`
2. Change `__init__`:

```python
def __init__(self, root_dir: str | Path | None = None, *, paths: StoragePaths | None = None):
    self._paths = paths or get_storage_paths()
    self.root = Path(root_dir) if root_dir is not None else self._paths.daily_root
    self.root.mkdir(parents=True, exist_ok=True)
```

3. In `save_minute` / `load_minute`, replace `self.root / "minute"` with `self._paths.minute_root / frequency / symbol` (create minute_root with `mkdir`).

4. Add method:

```python
ARCHIVE_CUTOFF = "2020-01-01"

def load_daily_extended(self, symbols: list, start_date: str, end_date: str) -> pd.DataFrame:
    start = pd.Timestamp(start_date)
    local_df = self.load_daily(symbols, start_date, end_date)
    if start >= pd.Timestamp(self.ARCHIVE_CUTOFF):
        return local_df

    archive_dir = self._paths.archive_daily_root
    if not archive_dir.exists():
        return local_df

    frames = [local_df] if not local_df.empty else []
    end_archive = min(pd.Timestamp(end_date), pd.Timestamp(self.ARCHIVE_CUTOFF) - pd.Timedelta(days=1))

    for year_dir in sorted(archive_dir.iterdir()):
        if not year_dir.is_dir():
            continue
        year = int(year_dir.name)
        if year < start.year or year > end_archive.year:
            continue
        for parq in sorted(year_dir.glob("*.parquet")):
            month = int(parq.stem)
            if year == start.year and month < start.month:
                continue
            if year == end_archive.year and month > end_archive.month:
                continue
            df = pd.read_parquet(parq)
            df["date"] = pd.to_datetime(df["date"])
            mask = (
                (df["date"] >= start)
                & (df["date"] <= end_archive)
                & (df["symbol"].isin(symbols))
            )
            sub = df[mask]
            if not sub.empty:
                frames.append(sub)

    if not frames:
        return pd.DataFrame()
    result = pd.concat(frames, ignore_index=True)
    result = result.drop_duplicates(subset=["date", "symbol"], keep="last")
    result.sort_values(["symbol", "date"], inplace=True)
    return result
```

- [ ] **Step 4: Run tests — expect PASS**

Run: `pytest tests/test_warehouse_dual_root.py tests/test_load_daily_extended.py tests/test_warehouse.py -v`

- [ ] **Step 5: Commit**

```bash
git add quant_engine/data/warehouse.py tests/test_warehouse_dual_root.py tests/test_load_daily_extended.py
git commit -m "feat: Warehouse dual root for minute on SSD and daily archive merge"
```

---

### Task 3: init_storage script

**Files:**
- Create: `scripts/init_storage.py`

- [ ] **Step 1: Create script**

```python
#!/usr/bin/env python3
"""Initialize SSD directory tree and raw symlinks."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from quant_engine.config import load_config
from quant_engine.data.paths import get_storage_paths

XIANYU_STOCK = Path("/Volumes/OWC4T/xianyu_astock_2000-2026")
XIANYU_MINUTE = Path(
    "/Volumes/OWC4T/xianyu_astock_2000-2026_min/股票历史数据（每周更新）/沪深分钟数据/Stock_15min_2000-now"
)


def main():
    load_config()
    paths = get_storage_paths()
    if not paths.ssd_available():
        print(f"ERROR: SSD not available at {paths.ssd_root}")
        sys.exit(1)

    dirs = [
        paths.minute_root / "15",
        paths.archive_daily_root,
        paths.backtest_root / "runs",
        paths.analysis_root / "factors",
        paths.qlib_root,
        paths.ssd_root / "raw",
        paths.meta_path.parent,
        paths.latest_run_cache.parent,
    ]
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)
        print(f"  mkdir {d}")

    raw = paths.ssd_root / "raw"
    links = {
        raw / "xianyu_astock_2000-2026": XIANYU_STOCK,
        raw / "minute_zip": XIANYU_MINUTE,
    }
    for link, target in links.items():
        if link.exists():
            print(f"  skip {link} (exists)")
            continue
        if not target.exists():
            print(f"  WARN target missing: {target}")
            continue
        link.symlink_to(target, target_is_directory=True)
        print(f"  link {link} -> {target}")

    if not paths.meta_path.exists():
        manifest = {
            "version": 1,
            "minute_15_import": {"completed_years": [], "last_updated": None},
            "daily_archive_import": {"completed_codes": [], "last_updated": None},
            "last_purge": None,
        }
        paths.meta_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        print(f"  wrote {paths.meta_path}")

    print("Done.")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run (SSD mounted)**

Run: `python scripts/init_storage.py`  
Expected: directories created, symlinks or WARN if xianyu missing

- [ ] **Step 3: Commit**

```bash
git add scripts/init_storage.py
git commit -m "feat: add init_storage script for SSD directory tree"
```

---

### Task 4: import_xianyu_minute script

**Files:**
- Create: `scripts/import_xianyu_minute.py`
- Create: `tests/fixtures/minute_sample.csv` (minimal 3-row fixture)
- Create: `tests/test_import_xianyu_minute.py`

- [ ] **Step 1: Probe one zip manually (document schema)**

Run on dev machine with SSD:

```bash
unzip -l "/Volumes/OWC4T/quant-data/raw/minute_zip/2010_15min.zip" | head -5
unzip -p "/Volumes/OWC4T/quant-data/raw/minute_zip/2010_15min.zip" | head -3
```

Record column names in script docstring. Typical xianyu columns: 日期/时间/代码/开盘/最高/最低/收盘/成交量/成交额 — adjust `COLUMN_MAP` accordingly after probe.

- [ ] **Step 2: Write failing test with fixture**

```python
# tests/test_import_xianyu_minute.py
import pandas as pd
import tempfile
import shutil
import zipfile
from pathlib import Path


def test_import_year_from_zip(tmp_path):
    from scripts.import_xianyu_minute import import_zip_to_parquet

    csv_content = "datetime,code,open,high,low,close,volume,amount\n2010-01-04 09:45:00,600519,1,2,0.5,1.5,100,150\n"
    zpath = tmp_path / "2010_15min.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("600519.csv", csv_content)

    minute_root = tmp_path / "minute"
    import_zip_to_parquet(zpath, minute_root, frequency="15")

    out = minute_root / "15" / "600519.SH" / "2010-01.parquet"
    assert out.exists()
    df = pd.read_parquet(out)
    assert len(df) == 1
    assert df.iloc[0]["symbol"] == "600519.SH"
```

- [ ] **Step 3: Implement `scripts/import_xianyu_minute.py`**

Core functions:

```python
def code_to_symbol(code: str) -> str:
    code = str(code).zfill(6)
    return f"{code}.SH" if code.startswith(("6", "9")) else f"{code}.SZ"


def import_zip_to_parquet(zip_path: Path, minute_root: Path, frequency: str = "15") -> int:
    """Returns rows written."""
    # unzip to temp, foreach csv -> parse -> groupby month -> save_minute via Warehouse
    ...


def main():
    # --year 2010 | --all | --force
    # update manifest minute_15_import.completed_years
```

Use `Warehouse(paths=paths)` and `save_minute()` — do not duplicate parquet logic.

- [ ] **Step 4: Run test**

Run: `pytest tests/test_import_xianyu_minute.py -v`

- [ ] **Step 5: Commit**

```bash
git add scripts/import_xianyu_minute.py tests/test_import_xianyu_minute.py tests/fixtures/
git commit -m "feat: import xianyu 15min zip to SSD minute parquet"
```

---

### Task 5: import_xianyu_daily_archive script

**Files:**
- Create: `scripts/import_xianyu_daily_archive.py`
- Create: `tests/test_import_xianyu_daily_archive.py`

- [ ] **Step 1: Write failing test**

```python
def test_import_archive_filters_pre2020(tmp_path):
    from scripts.import_xianyu_daily_archive import rows_to_archive

    rows = rows_to_archive("000001", tmp_path / "000001.csv")
    dates = [r["date"] for r in rows]
    assert all(d < "2020-01-01" for d in dates)
```

Create fixture CSV with one 2019 row and one 2020 row; assert only 2019 exported.

- [ ] **Step 2: Implement script**

```python
XIANYU_BFQ = Path("/Volumes/OWC4T/xianyu_astock_2000-2026/股票4.14/每只股票一个文件/不复权")

COLUMN_MAP = {
    "日期": "date", "开盘价": "open", "最高价": "high", "最低价": "low",
    "收盘价": "close", "成交量（股）": "volume", "成交额（元）": "amount",
    "换手率": "turnover", "涨幅%": "pct_chg", "滚动市盈率": "pe_ttm", "市净率": "pb_mrq",
}
CUTOFF = "2020-01-01"
```

- Read CSV per code
- Filter `date < CUTOFF`
- Add `symbol` via `code_to_symbol`
- Append to `{archive_daily_root}/{year}/{month:02d}.parquet` with dedup `(date, symbol)`
- Update manifest `daily_archive_import.completed_codes`
- CLI: `--code 600519` | `--all` | `--force`

- [ ] **Step 3: Run test + commit**

Run: `pytest tests/test_import_xianyu_daily_archive.py -v`

```bash
git commit -m "feat: import pre-2020 daily archive from xianyu CSV"
```

---

### Task 6: ResultStore SSD + latest_run cache

**Files:**
- Modify: `quant_engine/auto_research/store.py`
- Create: `tests/test_result_store_ssd.py`

- [ ] **Step 1: Write failing test**

```python
def test_save_run_writes_latest_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANT_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("QUANT_LOCAL_ROOT", str(tmp_path / "local"))
    import quant_engine.config as c; c._config = None
    import quant_engine.data.paths as p; p._paths = None

    from quant_engine.auto_research.store import ResultStore
    from quant_engine.data.paths import get_storage_paths

    paths = get_storage_paths()
    (tmp_path / "ssd").mkdir()
    (tmp_path / "local" / "cache").mkdir(parents=True)

    store = ResultStore()
    manifest = {"mode": "test", "n_combos": 1}
    results = [{"combo_id": "c1", "strategy_id": "t", "factors": ["a"],
                "window_start": "2020-01-01", "window_end": "2020-12-31",
                "window_type": "baseline", "metrics": {"sharpe": 1.2},
                "equity_curve": [], "trades": []}]
    store.save_run(manifest, results)

    assert paths.latest_run_cache.exists()
    cache = json.loads(paths.latest_run_cache.read_text())
    assert cache["n_combos"] == 1
```

- [ ] **Step 2: Modify ResultStore**

```python
from quant_engine.data.paths import StorageUnavailableError, get_storage_paths

class ResultStore:
    def __init__(self, data_dir: str | Path | None = None):
        self._paths = get_storage_paths()
        base = Path(data_dir) if data_dir else self._paths.backtest_root
        self._runs_dir = base / "runs"
        ...

    def save_run(self, manifest, results) -> str:
        if not self._paths.ssd_available():
            raise StorageUnavailableError(...)
        # existing save logic ...
        self._write_latest_cache(run_id, manifest, results_df)
        return run_id

    def _write_latest_cache(self, run_id, manifest, results_df):
        cache = {
            "run_id": run_id,
            "created_at": manifest.get("created_at"),
            "mode": manifest.get("mode"),
            "n_combos": manifest.get("n_combos"),
            "top_sharpe": results_df.nlargest(5, "sharpe")[["combo_id", "sharpe"]].to_dict("records")
            if "sharpe" in results_df.columns else [],
        }
        self._paths.latest_run_cache.parent.mkdir(parents=True, exist_ok=True)
        self._paths.latest_run_cache.write_text(json.dumps(cache, indent=2), encoding="utf-8")
```

- [ ] **Step 3: Run test + commit**

Run: `pytest tests/test_result_store_ssd.py -v`

---

### Task 7: Migrate orchestrator, CLI, factor analysis, minute_source

**Files:**
- Modify: `quant_engine/auto_research/orchestrator.py`
- Modify: `quant_engine/__main__.py`
- Modify: `scripts/run_factor_analysis.py`
- Modify: `quant_engine/data/minute_source.py`
- Modify: `quant_engine/auto_research/kb.py` (optional: accept `kb_path`)

- [ ] **Step 1: orchestrator — use extended daily load**

In `orchestrator.py`, replace `self._wh.load_daily(...)` with `self._wh.load_daily_extended(...)` in `_run_baseline` and `_run_regular_cycle`.

Guard `store.save_run`: catch `StorageUnavailableError`, log error, return without crash.

- [ ] **Step 2: __main__.py — split kb vs store paths**

Replace every:

```python
kb = FactorKB(data_dir=cfg.auto_research.data_dir)
store = ResultStore(data_dir=cfg.auto_research.data_dir)
```

With:

```python
from quant_engine.data.paths import get_storage_paths
paths = get_storage_paths()
kb = FactorKB(data_dir=str(paths.kb_dir))
store = ResultStore()
```

Apply to: `start`, `status`, `combo add/list`, `runs leaderboard/diff`.

- [ ] **Step 3: run_factor_analysis.py defaults**

```python
from quant_engine.data.paths import get_storage_paths

paths = get_storage_paths()
DEFAULT_FACTOR_DIR = paths.analysis_root / "factors"
```

Update `@click.option` defaults for `--html`, `--charts`, `--weights`.

- [ ] **Step 4: minute_source**

```python
def __init__(self, warehouse: Warehouse | None = None):
    self._warehouse = warehouse or Warehouse()  # picks up StoragePaths automatically
```

- [ ] **Step 5: Run existing tests**

Run: `pytest tests/test_auto_research_orchestrator.py tests/test_auto_research_integration.py -v`

- [ ] **Step 6: Commit**

```bash
git commit -m "refactor: wire modules to StoragePaths for kb vs backtest split"
```

---

### Task 8: Web API SSD fallback

**Files:**
- Modify: `quant_engine/web/server.py`

- [ ] **Step 1: Add helper**

```python
def _get_result_store():
    from quant_engine.auto_research.store import ResultStore
    from quant_engine.data.paths import get_storage_paths
    return ResultStore(), get_storage_paths()
```

- [ ] **Step 2: Update `/api/auto-research/runs`**

```python
@app.get("/api/auto-research/runs")
async def list_auto_runs():
    store, paths = _get_result_store()
    if not paths.ssd_available():
        cache_path = paths.latest_run_cache
        if cache_path.exists():
            return {"ssd_required": True, "latest": json.loads(cache_path.read_text()), "runs": []}
        return {"ssd_required": True, "runs": [], "error": "SSD not mounted"}
    return {"ssd_required": False, "runs": store.list_runs()}
```

Apply same pattern to `/results`, `/runs/{run_id}`, `/runs/{run_id}/combos/{combo_id}`.

- [ ] **Step 3: Replace `Warehouse(BASE_DIR / "data" / "warehouse")` with `Warehouse()`** throughout server.py (daily refresh, scoring, etc.).

- [ ] **Step 4: Manual smoke test**

Run web server, hit `/api/auto-research/runs` with SSD mounted and unmounted.

- [ ] **Step 5: Commit**

```bash
git commit -m "feat: SSD-aware auto-research web API with latest_run fallback"
```

---

### Task 9: storage purge CLI

**Files:**
- Create: `quant_engine/storage/purge.py`
- Modify: `quant_engine/__main__.py`
- Create: `tests/test_storage_purge.py`

- [ ] **Step 1: Write failing test**

```python
def test_purge_runs_dry_run_does_not_delete(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANT_SSD_ROOT", str(tmp_path))
    # create old run dir with manifest dated 2020-01-01
    # dry_run -> dir still exists
    # confirm -> dir deleted
```

- [ ] **Step 2: Implement purge module**

```python
# quant_engine/storage/purge.py
def purge_runs(paths: StoragePaths, older_than_days: int, *, dry_run: bool) -> list[str]:
    ...

def purge_analysis(paths: StoragePaths, older_than_days: int, *, dry_run: bool) -> list[str]:
    ...
```

Reject `--target minute` with clear message.

Update `meta/storage_manifest.json` `last_purge` on `--confirm`.

- [ ] **Step 3: Register CLI**

```python
@cli.group()
def storage():
    """Storage management"""
    pass

@storage.command()
@click.option("--target", type=click.Choice(["runs", "analysis"]), required=True)
@click.option("--older-than", type=int, required=True)
@click.option("--dry-run", is_flag=True, default=False)
@click.option("--confirm", is_flag=True, default=False)
def purge(target, older_than, dry_run, confirm):
    ...
```

- [ ] **Step 4: Run tests + commit**

Run: `pytest tests/test_storage_purge.py -v`

```bash
git commit -m "feat: add storage purge CLI for runs and analysis"
```

---

### Task 10: End-to-end verification

- [ ] **Step 1: Init SSD layout**

Run: `python scripts/init_storage.py`

- [ ] **Step 2: Import one year of minute data (smoke)**

Run: `python scripts/import_xianyu_minute.py --year 2010`

Verify: `{ssd}/warehouse/minute/15/600519.SH/2010-*.parquet` exists

- [ ] **Step 3: Import one stock archive (smoke)**

Run: `python scripts/import_xianyu_daily_archive.py --code 600519`

Verify: `{ssd}/warehouse/archive/daily_pre2020/2019/12.parquet` contains 600519.SH rows

- [ ] **Step 4: Run full test suite**

Run: `pytest tests/ -v --ignore=tests/test_auto_research_integration.py`  
(Integration may need network/LLM — run separately if configured)

- [ ] **Step 5: Final commit if any fixups**

```bash
git commit -m "chore: tiered storage E2E verification fixes"
```

---

## Spec Coverage Checklist

| Spec § | Task |
|--------|------|
| §3 目录布局 | Task 3 init_storage |
| §4 StoragePaths | Task 1 |
| §4 Warehouse 双根 | Task 2 |
| §5.2 15min 导入 | Task 4 |
| §5.3 pre-2020 归档 | Task 5 |
| §6 ResultStore | Task 6 |
| §6 orchestrator/factors/web | Tasks 7–8 |
| §7 purge CLI | Task 9 |
| §9 测试 | Tasks 1–2, 4–6, 9 + Task 10 |

## Non-Goals (do not implement)

- 5min/30min/60min import
- Auto retention / cron
- Web purge UI
- Whole project migration to SSD
- pre-2020 qfq conversion (archive stays bfq per spec)

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-06-06-tiered-storage.md`.

**Two execution options:**

1. **Subagent-Driven (recommended)** — dispatch a fresh subagent per task, review between tasks, fast iteration

2. **Inline Execution** — execute tasks in this session using executing-plans, batch execution with checkpoints

Which approach?
