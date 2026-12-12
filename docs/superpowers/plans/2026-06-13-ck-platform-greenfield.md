# ck-platform Greenfield Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `ck-platform` — a greenfield monorepo with layered isolation (data / research / validate / sim / web), Research Lanes, three-layer validation (L1/L2/L3), SSD logging, and release-gated acceptance — **without modifying `quant-engine`**.

**Architecture:** Monorepo under `packages/ck-*`; cross-layer imports only via `ck-contracts`; IPC via `runtime/` + SSD paths; shared A-share execution guards in `ck_contracts.execution`; `ck-logd` independently runnable.

**Tech Stack:** Python 3.11+, hatch/uv workspace, pydantic v2, pandas/pyarrow, baostock, FastAPI/uvicorn, click, loguru, pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-06-13-platform-decouple-design.md`

**Repo location:** `~/Projects/ck-platform` (sibling to `quant-engine`, **Mac 内置盘** — 见 Spec §2.3)

---

## File Map (by phase)

| Phase | Packages / dirs | Key deliverables |
|-------|-----------------|------------------|
| S0 | `ck-contracts`, `ck-logd`, `config/`, `tests/contract/` | paths, logging, execution stubs, logd quota, CI import matrix |
| S1 | `ck-data` | DataCleaner port, warehouse Reader/Writer, `ck-data ingest` |
| S2 | `ck-research` | LaneContext, worker, ResultStore, grid CLI, pending_validation |
| S2b | `ck-validate` | T/D/S/L/O checks, Deflated Sharpe O6, audit reports |
| S3 | `config/research/lanes/small_cap/` | second lane + isolation tests |
| S4 | `ck-market`, `ck-sim` | quotes feed, multi-account sim, score job |
| S5 | `ck-web` | thin API, log tail, research/sim dashboards |
| S6 | `tests/acceptance/` | A1–A8, L1–L8, VA1–VA9 → `release/v0.1.0` |
| **S7** | Wave 1（§17） | R-01–R-07, R-24；RB1–RB3 → **v0.1.0 门禁** |
| S8 | Wave 2（§17） | health、告警、factor cache、O7、backup |
| S9 | Wave 3（§17） | E2、IC decay、run 对比 UI、性能 CI |
| S10 | Wave 4（§17） | PIT、ck-portfolio、ck-live 设计 doc |

---

## Phase S0: Repository skeleton + contracts + logd

### Task 1: Initialize git repo and workspace

**Files:**
- Create: `~/Projects/ck-platform/pyproject.toml`
- Create: `~/Projects/ck-platform/.gitignore`
- Create: `~/Projects/ck-platform/README.md`

- [ ] **Step 1: Create directory and git init**

```bash
mkdir -p ~/Projects/ck-platform
cd ~/Projects/ck-platform
git init
git checkout -b develop
```

- [ ] **Step 2: Root pyproject.toml (workspace)**

```toml
[tool.uv.workspace]
members = [
  "packages/ck-contracts",
  "packages/ck-logd",
  "packages/ck-data",
  "packages/ck-validate",
  "packages/ck-research",
  "packages/ck-sim",
  "packages/ck-market",
  "packages/ck-web",
]

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["packages/ck-contracts/src", "packages/ck-logd/src"]
asyncio_mode = "auto"

[tool.ruff]
line-length = 100
target-version = "py311"
```

- [ ] **Step 3: .gitignore**

```
.venv/
__pycache__/
*.pyc
runtime/
.env
.DS_Store
dist/
*.egg-info/
```

- [ ] **Step 4: Commit**

```bash
git add pyproject.toml .gitignore README.md
git commit -m "chore: initialize ck-platform monorepo workspace"
```

---

### Task 2: ck-contracts — storage paths

**Files:**
- Create: `packages/ck-contracts/pyproject.toml`
- Create: `packages/ck-contracts/src/ck_contracts/__init__.py`
- Create: `packages/ck-contracts/src/ck_contracts/paths.py`
- Create: `packages/ck-contracts/tests/test_paths.py`

- [ ] **Step 1: Write failing test**

```python
# packages/ck-contracts/tests/test_paths.py
from pathlib import Path
import os
import pytest
from ck_contracts.paths import StoragePaths, resolve_logs_path

def test_logs_path_on_ssd(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))
    sp = StoragePaths.from_env()
    assert sp.logs_root == tmp_path / "logs"
    p = resolve_logs_path("research", lane_id="trend")
    assert p == tmp_path / "logs" / "research" / "lanes" / "trend"
```

- [ ] **Step 2: Run test — expect FAIL**

```bash
cd ~/Projects/ck-platform/packages/ck-contracts
uv run pytest tests/test_paths.py -v
```

- [ ] **Step 3: Implement paths.py**

```python
# packages/ck-contracts/src/ck_contracts/paths.py
from __future__ import annotations
import os
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class StoragePaths:
    ssd_root: Path
    local_root: Path
    logs_root: Path
    warehouse_root: Path
    backtest_root: Path
    audit_root: Path

    @classmethod
    def from_env(cls) -> StoragePaths:
        ssd = Path(os.environ.get("CK_SSD_ROOT", "/Volumes/OWC4T/ck-platform-data"))
        local = Path(os.environ.get("CK_LOCAL_ROOT", "runtime"))
        return cls(
            ssd_root=ssd,
            local_root=local,
            logs_root=ssd / "logs",
            warehouse_root=ssd / "warehouse",
            backtest_root=ssd / "backtest",
            audit_root=ssd / "audit",
        )

def resolve_logs_path(service: str, *, lane_id: str | None = None, account_id: str | None = None) -> Path:
    base = StoragePaths.from_env().logs_root / service
    if lane_id:
        return base / "lanes" / lane_id
    if account_id:
        return base / "accounts" / account_id
    return base
```

- [ ] **Step 4: Package pyproject.toml**

```toml
[project]
name = "ck-contracts"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = ["pydantic>=2.5", "pyyaml>=6.0"]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/ck_contracts"]
```

- [ ] **Step 5: Run test — expect PASS; commit**

---

### Task 3: ck-contracts — logging (500MB rotation)

**Files:**
- Create: `packages/ck-contracts/src/ck_contracts/logging.py`
- Create: `packages/ck-contracts/tests/test_logging.py`

- [ ] **Step 1: Failing test — log file created under SSD path**

```python
def test_setup_service_logging_creates_file(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))
    from ck_contracts.logging import setup_service_logging
    logger = setup_service_logging("data", level="INFO", max_file_mb=500)
    logger.info("hello ingest")
    files = list((tmp_path / "logs" / "data").glob("*.log"))
    assert len(files) == 1
    assert "hello ingest" in files[0].read_text(encoding="utf-8")
```

- [ ] **Step 2: Implement setup_service_logging**

Use loguru: `enqueue=True`, custom sink with size check; on ≥ `max_file_mb * 1024**2` rotate to `_part{N}.log`.

- [ ] **Step 3: Run tests; commit**

---

### Task 4: ck-contracts — execution guards (L2 shared)

**Files:**
- Create: `packages/ck-contracts/src/ck_contracts/execution.py`
- Create: `packages/ck-contracts/tests/test_execution.py`

- [ ] **Step 1: Failing tests**

```python
from ck_contracts.execution import is_tradable, execution_rules_hash

def test_limit_up_blocks_buy():
    ok, reason = is_tradable("buy", limit_status="limit_up", is_st=False, is_corrupt=False)
    assert ok is False
    assert "limit_up" in reason

def test_nan_signal_not_rankable():
    from ck_contracts.execution import is_signal_valid
    assert is_signal_valid(float("nan")) is False

def test_rules_hash_stable():
    h1 = execution_rules_hash()
    h2 = execution_rules_hash()
    assert h1 == h2
```

- [ ] **Step 2: Implement is_tradable / is_signal_valid / execute_trade skeleton**

Port logic from `quant_engine/backtest/signal_adapter.py` (reference only — copy code, do not import).

- [ ] **Step 3: Run tests; commit**

---

### Task 5: Config skeleton

**Files:**
- Create: `config/storage.yaml`, `config/logd/quota.yaml`, `config/data/cleaner.yaml`, `config/validate/defaults.yaml`

Use exact content from spec §4, §14.2, §15.

- [ ] **Step 1: Add files**
- [ ] **Step 2: `ck_contracts/config_loader.py` — load only allowed globs per service**
- [ ] **Step 3: Test load storage.yaml; commit**

---

### Task 6: ck-logd package

**Files:**
- Create: `packages/ck-logd/pyproject.toml`
- Create: `packages/ck-logd/src/ck_logd/__main__.py`
- Create: `packages/ck-logd/src/ck_logd/daemon.py`
- Create: `packages/ck-logd/src/ck_logd/quota.py`
- Create: `packages/ck-logd/tests/test_quota.py`

- [ ] **Step 1: Test quota reclaim — dir over 10GB deletes oldest until 1GB freed (use tmp small thresholds)**

- [ ] **Step 2: Implement scan loop reading `config/logd/quota.yaml`**

- [ ] **Step 3: CLI `ck-logd serve` with `runtime/logd/logd.lock` singleton**

- [ ] **Step 4: Integration — run logd + write dummy logs; verify reclaim**

- [ ] **Step 5: Commit**

---

### Task 7: CI import matrix (contract tests)

**Files:**
- Create: `tests/contract/test_import_isolation.py`
- Create: `.github/workflows/ci.yml` (optional if no GitHub — local script `scripts/check_imports.py`)

- [ ] **Step 1: Test that ck_web pyproject has no ck_research dependency**

```python
def test_ck_web_no_research_dep():
    import tomllib
    data = tomllib.loads(Path("packages/ck-web/pyproject.toml").read_bytes())
    deps = data["project"].get("dependencies", [])
    assert not any("ck-research" in d for d in deps)
```

- [ ] **Step 2: Commit — S0 milestone**

**S0 done when:** `ck-logd serve` runs; logs write to `${SSD}/logs/`; contract tests pass.

---

## Phase S1: ck-data

> Spec §16：ingest / market / backfill 与 Web 解耦；见 `2026-06-13-platform-decouple-design.md` §16。

### Task 8: Port DataCleaner

**Files:**
- Create: `packages/ck-data/src/ck_data/cleaner.py` (port from `quant_engine/data/cleaner.py`)
- Create: `packages/ck-data/tests/test_cleaner.py`

- [ ] Port `_step25_limit`, `_step2_suspension`, ST marking (`_is_st`), `_is_corrupt` on NaN OHLCV
- [ ] Test: limit_up row has `_limit_status=limit_up`
- [ ] Commit

### Task 9: Warehouse Reader/Writer

**Files:**
- Create: `packages/ck-data/src/ck_data/warehouse.py`
- Create: `packages/ck-data/tests/test_warehouse.py`

- [ ] Reader: `load_daily_extended(symbols, start, end)` read-only parquet from `StoragePaths.warehouse_root`
- [ ] Writer: `save_daily` used only by ingest
- [ ] Commit

### Task 10a: DataSource registry + baostock plugin

**Files:**
- Create: `packages/ck-data/src/ck_data/sources/base.py`, `registry.py`, `baostock.py`
- Create: `config/data/sources/baostock.yaml`
- Create: `packages/ck-data/tests/test_source_registry.py`

- [ ] `REGISTRY` dict; `ck-data source list` / `source doctor --source baostock`
- [ ] Port resumable fetch from `quant_engine/data/baostock_source.py`
- [ ] Commit

### Task 10: ck-data ingest CLI

**Files:**
- Create: `packages/ck-data/src/ck_data/__main__.py`
- Create: `packages/ck-data/src/ck_data/ingest.py`

- [ ] `ck-data ingest --config config/data/ingest.yaml`
- [ ] `--mode incremental|full`; `catch_up_on_start` reads `last_refresh.json`
- [ ] Baostock resumable fetch → cleaner → warehouse
- [ ] Write `runtime/ingest/last_refresh.json` + `ingest/quality_report.json`
- [ ] **R-01** Write `${SSD}/warehouse/manifest.json` (ingest_id, schema_version, domain row_counts)
- [ ] Log via `setup_service_logging("data")`
- [ ] Commit

### Task 10b: ck-data backfill + status CLI

**Files:**
- Create: `packages/ck-data/src/ck_data/backfill.py`, `status.py`
- Create: `config/data/backfill.yaml`
- Create: `docs/operations/data-backfill.md`

- [ ] `ck-data backfill --source --domain --start --end [--symbols-file]`
- [ ] `ck-data status` (last_refresh, domain row counts, latest trade date)
- [ ] Shared Writer path with ingest; write `backfill/manifest.json`
- [ ] Commit

### Task 10c: launchd templates (ingest + market)

**Files:**
- Create: `deploy/launchd/com.ckplatform.ingest.plist`
- Create: `deploy/launchd/com.ckplatform.market.plist`
- Create: `docs/operations/scheduling.md`

- [ ] Document install to `~/Library/LaunchAgents/`; **no** Web dependency
- [ ] Ingest 01:30; market 09:14–15:05 session wrapper
- [ ] Commit

**S1 done when:** ingest populates SSD warehouse; `backfill` can fill a date range; `status` shows freshness; launchd docs exist.

---

## Phase S2: ck-research (trend lane)

### Task 11: LaneContext + config

**Files:**
- Create: `packages/ck-research/src/ck_research/lane.py`
- Create: `config/research/defaults.yaml`
- Create: `config/research/lanes/trend/lane.yaml`, `grid.yaml`, `oos.yaml`

- [ ] `LaneContext.from_config(lane_id)` resolves isolated paths:
  - `runtime/research/lanes/{lane}/kb.parquet`
  - `runtime/research/lanes/{lane}/progress.json`
  - `${SSD}/backtest/lanes/{lane}/runs/`
- [ ] Test: trend vs small_cap paths never overlap
- [ ] `lane.yaml` `data.required_domains` + `max_stale_days` (§16.5.2 preflight)
- [ ] Preflight rejects run when `last_refresh` stale (mock test)
- [ ] Commit

### Task 12: Factor registry + worker

**Files:**
- Create: `packages/ck-research/src/ck_research/factors/` (port factor_hub subset for trend)
- Create: `packages/ck-research/src/ck_research/worker.py`
- Create: `packages/ck-research/tests/test_worker.py`

- [ ] Worker uses `ck_contracts.execution` for backtest loop
- [ ] NaN signals excluded from ranking (L2)
- [ ] `workers: 1` default from config
- [ ] Commit

### Task 13: ResultStore + pending_validation

**Files:**
- Create: `packages/ck-research/src/ck_research/store.py`

- [ ] On run complete: `manifest.validation_status=pending`
- [ ] **R-02** manifest fields: `git_commit`, `config_digest`, `warehouse_snapshot_id`, `execution_rules_hash`
- [ ] Append `pending_validation.json`
- [ ] Log WARN with `ck-validate audit` command
- [ ] Commit

### Task 14: Grid CLI

**Files:**
- Create: `packages/ck-research/src/ck_research/__main__.py`

- [ ] `ck-research run --lane trend --mode grid_baseline`
- [ ] `ck-research oos --lane trend`
- [ ] Commit

**S2 done when:** trend grid run completes; progress.json updates; pending_validation populated.

---

## Phase S2b: ck-validate

### Task 15: Audit framework

**Files:**
- Create: `packages/ck-validate/src/ck_validate/report.py`
- Create: `packages/ck-validate/src/ck_validate/runner.py`
- Create: `packages/ck-validate/src/ck_validate/checks/trades.py` (T1–T4)
- Create: `packages/ck-validate/src/ck_validate/checks/data.py` (D1–D4)
- Create: `packages/ck-validate/src/ck_validate/checks/st.py` (S1–S2)
- Create: `packages/ck-validate/src/ck_validate/checks/lookahead.py` (L1–L3)
- Create: `packages/ck-validate/src/ck_validate/checks/oos.py` (O1–O5, port validate_positive_combos)

- [ ] Each check returns `{id, status, detail}`
- [ ] Write `${SSD}/audit/lanes/{lane}/runs/{run_id}/summary.html`
- [ ] Commit

### Task 16: Deflated Sharpe O6

**Files:**
- Create: `packages/ck-validate/src/ck_validate/checks/deflated_sharpe.py`

- [ ] Implement Bailey & López de Prado deflated Sharpe (reference formula; unit test with known inputs)
- [ ] Fail if deflated Sharpe < threshold when grid tried N combos
- [ ] **§17 Wave 1**：grid lane `config/validate/defaults.yaml` → `fail_on` 含 **O6**；未 PASS 禁止晋升 sim
- [ ] Commit

### Task 17: ck-validate CLI

- [ ] `ck-validate audit --lane trend --run-id R`
- [ ] `ck-validate audit --lane trend --pending`
- [ ] Update pending_validation status to `validated` / `failed`
- [ ] Commit

### Task 18: E1 execution parity test

**Files:**
- Create: `tests/contract/test_execution_parity.py`

- [ ] Assert research worker and (future) sim use same `execution_rules_hash()`
- [ ] Commit

**S2b done when:** VA1–VA4 pass on synthetic bad run.

---

## Phase S3: Second lane (small_cap)

### Task 19: small_cap lane configs + universe

- [ ] Add `config/research/lanes/small_cap/*`
- [ ] Universe mode `small_cap_bottom` in lane.yaml
- [ ] Run isolation test A2/A3 (automated in `tests/acceptance/test_lane_isolation.py`)
- [ ] Commit

---

## Phase S4: ck-market + ck-sim

### Task 20: ck-market quotes feed

- [ ] Port Tencent fetch from `quant_engine/sim_trading/data.py`
- [ ] Write `runtime/market/quotes.json` atomically (tmp + rename)
- [ ] `feed.yaml`: `interval_sec`, session window (§16.4)
- [ ] Commit

### Task 21: ck-sim multi-account

**Files:**
- Create: `config/sim/accounts/trend_main.yaml`, `config/sim/defaults.yaml` (§16.10.5)
- Create: `packages/ck-sim/src/ck_sim/account.py`, `engine.py`, `score.py`, `supervisor.py`

- [ ] Account state: `runtime/sim/{account_id}/account.json`
- [ ] Scores: `runtime/scores/{account_id}.parquet`
- [ ] `ck-sim run --account trend_main` uses `ck_contracts.execution` (ask1/bid1, commission, slippage — §16.10 P0)
- [ ] `ck-sim score`: warehouse lookback + optional quotes patch (§16.9.3); **不**写 warehouse
- [ ] `ck-sim supervisor` reads accounts/*.yaml
- [ ] Contract tests **SA1–SA3** (§16.10.6)
- [ ] Commit

### Task 21b: Sim accuracy disclaimer (Web)

- [ ] `ck-web` sim 页展示 `accuracy.disclaimer` 文案（SA6）
- [ ] Commit

---

## Phase S5: ck-web

### Task 22: Thin FastAPI app

**Files:**
- Create: `packages/ck-web/src/ck_web/app.py`
- Create: `packages/ck-web/src/ck_web/routes/` (research, sim, logs, health)

- [ ] **No** import ck_research / ck_data.ingest
- [ ] Singleton `runtime/web/web.lock`
- [ ] On startup: attach or spawn ck-logd (see spec §14.4)
- [ ] Routes:
  - `GET /api/research/lanes`
  - `GET /api/research/lanes/{lane}/pending-validation`
  - `POST /api/research/lanes/{lane}/runs/{run_id}/audit` → subprocess `ck-validate`
  - `GET /api/logs/...`
  - `GET /api/sim/accounts`
- [ ] Commit

### Task 23: Minimal UI templates

- [ ] Port/adapt `auto.html`, dashboard patterns from quant-engine (reference only)
- [ ] Pending validation badge
- [ ] Commit

---

## Phase S6: Acceptance + release

### Task 24: Acceptance test suite

**Files:**
- Create: `tests/acceptance/test_isolation.py` (A1–A8)
- Create: `tests/acceptance/test_logging.py` (L1–L8)
- Create: `tests/acceptance/test_validate.py` (VA1–VA9)

- [ ] Document run: `uv run pytest tests/acceptance -v`
- [ ] All green on develop
- [ ] Commit

### Task 25: Release v0.1.0

**前置**：S0–S7 完成；Wave 0 acceptance + **RB1–RB3**（§17.5）全绿。

```bash
git checkout -b release/v0.1.0
# doc-only fixes if needed
git tag v0.1.0
git checkout main && git merge release/v0.1.0
```

- [ ] `docs/OPERATIONS.md`: process list, launchd examples, Mac memory guidance
- [ ] Commit; tag

---

## Phase S7: Wave 1 — 研究可信（§17.4，v0.1.0 前）

> 推荐实现顺序：**R-02 → R-01 → R-04 → R-05 → R-07 → R-24**（R-03 与 R-04 可并行）。

### Task 26: R-02 Run reproducibility bundle

**Files:**
- Extend: `packages/ck-research/src/ck_research/store.py`
- Extend: `packages/ck-contracts/src/ck_contracts/schemas/manifest.py`

- [ ] `config_digest` = hash of lane yaml + grid yaml used for run
- [ ] `warehouse_snapshot_id` read from `${SSD}/warehouse/manifest.json`
- [ ] Test **RB1**: same snapshot + config → reproducible trades hash
- [ ] Commit

### Task 27: R-01 Warehouse manifest (if not done in Task 10)

- [ ] `ck-data ingest` / `backfill` append ingest record to warehouse manifest
- [ ] `ck-data status` prints `warehouse_snapshot_id` (latest ingest_id)
- [ ] Commit

### Task 28: R-04 Trading calendar

**Files:**
- Create: `packages/ck-data/src/ck_data/calendar.py`
- Create: `packages/ck-data/tests/test_calendar.py`

- [ ] `is_trading_day`, `last_closed_trading_day`, `next_trading_day`
- [ ] Used by ingest catch-up, research preflight, sim session
- [ ] Commit

### Task 29: R-03 Instrument master

**Files:**
- Create: `packages/ck-data/src/ck_data/instruments.py`
- Write: `${SSD}/warehouse/meta/instruments.parquet`

- [ ] Fields: symbol, list_date, delist_date, board, is_st (as-of from cleaner history)
- [ ] Universe selection reads instrument master
- [ ] Commit

### Task 30: R-24 Promotion audit trail

**Files:**
- Create: `runtime/audit/promotions.json` (schema in ck-contracts)
- Extend: sim account create / promotion flow

- [ ] Record: combo_id, lane_id, run_id, audit_report_path, promoted_at, promoted_by
- [ ] Test **RB3**
- [ ] Commit

### Task 31: Wave 1 acceptance RB1–RB3

**Files:**
- Create: `tests/acceptance/test_roadmap_wave1.py`

- [ ] RB1 reproducibility
- [ ] RB2 O6 blocks promotion
- [ ] RB3 promotions.json audit trail
- [ ] Commit

**S7 done when:** RB1–RB3 green; O6 in `fail_on` for grid lanes.

---

## Phase S8: Wave 2 — 运维与因子工程（§17.4，v0.2.x）

### Task 32: R-20 / R-21 Health + alerts

- [ ] `GET /api/health`: warehouse_snapshot_id, last_refresh, quotes mtime, logd pid
- [ ] ingest/market ERROR → optional macOS notification / webhook (`config/ops/alerts.yaml`)
- [ ] Test **RB4**
- [ ] Commit

### Task 33: R-08 Factor cache versioning

- [ ] Cache path includes `warehouse_snapshot_id` + factor param hash
- [ ] Commit

### Task 34: R-09 Factor correlation preflight

- [ ] Before grid: warn/reject if any pair |corr| > threshold in lane pool
- [ ] Test **RB5**
- [ ] Commit

### Task 35: R-06 O7 BH-FDR + R-22 memory preflight + R-23 backup doc + R-25 schema migration

- [ ] `docs/operations/backup.md`
- [ ] `ck-research run` memory estimate preflight
- [ ] warehouse `schema_version` migration script template
- [ ] Commit

---

## Phase S9: Wave 3 — Sim 对账与 UI（§17.4，v0.3.x）

### Task 36: R-11 E2 reconcile CLI

- [ ] `ck-validate reconcile --lane --account --week`
- [ ] Test **RB6**
- [ ] Commit

### Task 37: R-10 / R-12 / R-13 / R-18 / R-26

- [ ] Weekly IC report; partial fill; run compare UI; provisional vs Baostock diff; perf CI benchmark
- [ ] Commit

---

## Phase S10: Wave 4 — 买方数据 + 实盘边界（§17.4，v1.x）

### Task 38: R-16 PIT fundamentals

- [ ] Tushare Pro source + validate P1
- [ ] Test **RB7**
- [ ] Commit

### Task 39: R-14 / R-15 ck-portfolio

- [ ] Port `quant_engine/risk/manager.py` patterns; supervisor capital weights
- [ ] Commit

### Task 40: R-19 ck-live design doc only

- [ ] `docs/superpowers/specs/ck-live-gateway-design.md` — gateway 抽象、vnpy Phase 3 边界，**无实现**
- [ ] Commit

---

## Spec coverage checklist

| Spec section | Plan tasks |
|--------------|------------|
| Multi-config | Task 5, 11, 21 |
| Greenfield repo | Task 1 |
| Layer isolation | Task 7, 22 |
| Research Lanes | Task 11, 19 |
| L1/L2/L3 validation | Task 4, 8, 12, 15–18 |
| Deflated Sharpe O6 | Task 16 |
| E1 execution parity | Task 4, 18 |
| ck-logd SSD 500MB/10GB | Task 3, 6 |
| ck-logd standalone | Task 6 |
| ck-web attach logd | Task 22 |
| Promotion gate | Task 17 + sim Task 21 |
| §16 数据层 / ingest / backfill | Task 10a–10c, 11 preflight |
| §16.9–§16.10 Sim 精度 / 双时间线 | Task 20, 21, 21b; SA1–SA3 release gate |
| **§17 Wave 1** | Task 26–31, RB1–RB3; **v0.1.0 门禁** |
| §17 Wave 2 | Task 32–35 |
| §17 Wave 3 | Task 36–37 |
| §17 Wave 4 | Task 38–40 |
| Git release branch | Task 25（需 S7） |

---

## Reference porting guide (quant-engine → ck-platform)

| Old path | New path | Notes |
|----------|----------|-------|
| `quant_engine/data/cleaner.py` | `ck_data/cleaner.py` | L1 |
| `quant_engine/backtest/signal_adapter.py` | `ck_contracts/execution.py` | L2 shared |
| `quant_engine/auto_research/worker.py` | `ck_research/worker.py` | Lane-aware |
| `quant_engine/auto_research/store.py` | `ck_research/store.py` | Per-lane paths |
| `quant_engine/sim_trading/data.py` | `ck_market/providers/tencent.py` | quotes feed |
| `quant_engine/sim_trading/factor_scoring.py` | `ck_sim/score.py` | `_patch_intraday_bars` §16.9.3 |
| `quant_engine/sim_trading/engine.py` | `ck_sim/engine.py` | must use `ck_contracts.execution` §16.10 |
| `scripts/validate_positive_combos.py` | `ck_validate/checks/oos.py` | L3 |
| `quant_engine/validation/cross_validator.py` | `ck_validate/checks/oos.py` | rolling OOS |

**Never** add `quant-engine` as a Python dependency.

---

## Disk layout（工程代码 vs 数据）

与 Spec **§2.3** 一致：**不要把 Git 仓库放进外置 SSD 数据目录。**

| 路径 | 磁盘 | 内容 |
|------|------|------|
| `~/Projects/ck-platform/` | 内置 NVMe | 源码、config、tests、`.venv`、`runtime/` |
| `$CK_SSD_ROOT/warehouse/` 等 | 外置 SSD | 行情、日志、回测、audit |

**Task 1 README 应写明：**

```markdown
## Layout
- Clone this repo to ~/Projects/ck-platform (internal disk).
- Set CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data for data only.
- Do not place the repository inside the SSD data directory.
```

**Task 5 `.env.example` 内容：**

```bash
CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data
CK_LOCAL_ROOT=./runtime
```

---

## Execution notes

- Run `ck-logd serve` before long research jobs if Web is not running.
- Mac default: `workers: 1` in `config/research/defaults.yaml`.
- SSD must be mounted (`CK_SSD_ROOT`); ingest and logs fail fast if missing.
- **Code stays on internal disk**; only data paths use `CK_SSD_ROOT`.

---

**Plan complete and saved to `docs/superpowers/plans/2026-06-13-ck-platform-greenfield.md`.**

**Two execution options:**

1. **Subagent-Driven (recommended)** — fresh subagent per task, review between tasks  
2. **Inline Execution** — execute in this session with executing-plans checkpoints  

**Which approach?**
