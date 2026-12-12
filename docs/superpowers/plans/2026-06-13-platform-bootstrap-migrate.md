# Platform Bootstrap + Migrate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make ck-platform fully runnable on `/Volumes/OWC4T/ck-platform-data` by read-only migration from quant-engine, rolling Top800 backtest 2020–2026, and E2E web/sim/validate.

**Architecture:** One-shot `ck-data migrate` copies daily/valuation/archive partitions; manifest + last_refresh bootstrap research preflight; port rolling universe from quant-engine; incremental ingest/valuation afterward.

**Tech Stack:** Python 3.11, ck-data/research/validate/sim/web/market, parquet warehouse, Baostock incremental.

**Spec:** [docs/superpowers/specs/2026-06-13-platform-bootstrap-migrate-design.md](../specs/2026-06-13-platform-bootstrap-migrate-design.md)

---

## File map

| File | Responsibility |
|------|----------------|
| `packages/ck-data/src/ck_data/migrate.py` | Copy + validate + manifest |
| `packages/ck-data/src/ck_data/__main__.py` | `migrate` subcommand |
| `packages/ck-data/tests/test_migrate.py` | migrate unit tests |
| `packages/ck-data/src/ck_data/pipeline.py` | trading_calendar in `resolve_date_range` |
| `packages/ck-research/src/ck_research/rolling_universe.py` | port rolling map + cache |
| `packages/ck-research/src/ck_research/worker.py` | `universe_by_date` filter |
| `packages/ck-research/src/ck_research/runner.py` | wire rolling prep before grid |
| `config/research/lanes/trend/lane.yaml` | liquidity_top 800 rolling |
| `config/research/lanes/trend/grid.yaml` | 2020–2026 window |
| `packages/ck-data/src/ck_data/valuation_backfill.py` | port backfill_valuation |
| `scripts/bootstrap_platform.sh` | one-shot operator script |
| `tests/acceptance/test_bootstrap_smoke.py` | E2E smoke on fixture |

---

## Wave W0 — Migrate CLI + bootstrap

### Task 1: migrate module skeleton

**Files:**
- Create: `packages/ck-data/src/ck_data/migrate.py`
- Create: `packages/ck-data/tests/test_migrate.py`
- Modify: `packages/ck-data/src/ck_data/__main__.py`

- [ ] **Step 1: Write failing test**

```python
def test_migrate_dry_run_lists_partitions(tmp_path, monkeypatch):
    src = tmp_path / "qe" / "data" / "warehouse" / "daily" / "2024"
    src.mkdir(parents=True)
    (src / "01.parquet").write_bytes(b"stub")  # replace with real mini parquet in impl
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    from ck_data.migrate import plan_migrate
    plan = plan_migrate(
        quant_engine_root=tmp_path / "qe",
        archive_root=None,
        domains=["daily"],
        dry_run=True,
    )
    assert plan["files_to_copy"] >= 1
```

- [ ] **Step 2:** Run pytest → FAIL (import error)

- [ ] **Step 3:** Implement `plan_migrate`, `run_migrate(dry_run, yes, resume)` with partition walk for daily/valuation/archive

- [ ] **Step 4:** Add `@main.command("migrate")` with flags from spec

- [ ] **Step 5:** pytest pass

- [ ] **Step 6:** Commit `feat(ck-data): add migrate from quant-engine`

### Task 2: manifest + last_refresh after migrate

**Files:**
- Modify: `packages/ck-data/src/ck_data/migrate.py`
- Modify: `packages/ck-data/tests/test_migrate.py`

- [ ] **Step 1:** Test that migrate writes `warehouse/manifest.json` and `runtime/ingest/last_refresh.json`

- [ ] **Step 2:** Reuse `append_manifest_record`, scan max date from copied daily

- [ ] **Step 3:** Commit `feat(ck-data): migrate writes manifest and last_refresh`

### Task 3: bootstrap script + env example

**Files:**
- Create: `scripts/bootstrap_platform.sh`
- Modify: `config/env/.env.example` (or create if missing)
- Modify: `docs/OPERATIONS.md`

- [ ] **Step 1:** Script creates `ck-platform-data` tree, runs migrate `--dry-run` then prompts `--yes`

- [ ] **Step 2:** Document env vars and migration sources

- [ ] **Step 3:** Commit `docs: platform bootstrap and migrate guide`

---

## Wave W1 — Calendar + real migrate

### Task 4: trading_calendar in ingest pipeline

**Files:**
- Modify: `packages/ck-data/src/ck_data/pipeline.py`
- Modify: `packages/ck-research/src/ck_research/lane.py` (preflight stale by trading days)
- Test: extend `packages/ck-data/tests/test_ingest.py` or pipeline test

- [ ] **Step 1:** Test `resolve_date_range` uses `last_closed_trading_day()` for `end`

- [ ] **Step 2:** Import from `ck_data.trading_calendar`

- [ ] **Step 3:** Commit `feat(ck-data): wire trading calendar into ingest date range`

### Task 5: Run migrate on real data (operator)

- [ ] **Step 1:** `export CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data CK_LOCAL_ROOT=./runtime`

- [ ] **Step 2:** `ck-data migrate --from-quant-engine ~/Projects/quant-engine --from-archive /Volumes/OWC4T/quant-data/warehouse/archive/daily_pre2020 --domains daily,valuation,archive --yes`

- [ ] **Step 3:** `ck-data status` shows snapshot_id + latest_trade_date

- [ ] **Step 4:** Record outcome in `docs/superpowers/memory/TASK-LEDGER.md`

---

## Wave W2 — Rolling Top800 + trend grid

### Task 6: rolling_universe module

**Files:**
- Create: `packages/ck-research/src/ck_research/rolling_universe.py`
- Create: `packages/ck-research/tests/test_rolling_universe.py`

- [ ] **Step 1:** Port `build_rolling_universe_map`, `prepare_rolling_liquidity_backtest_cached`, `universe_for_date` from quant-engine (adapt imports to `WarehouseReader`, lane config dict)

- [ ] **Step 2:** Test fixed panel produces stable week keys and len(symbols) <= top_n

- [ ] **Step 3:** Commit `feat(research): rolling weekly liquidity universe`

### Task 7: BacktestWorker universe_by_date

**Files:**
- Modify: `packages/ck-research/src/ck_research/worker.py`
- Modify: `packages/ck-research/tests/test_worker.py`

- [ ] **Step 1:** Test signal on date D only uses symbols in `universe_by_date[D]`

- [ ] **Step 2:** Implement filter in buy/sell paths

- [ ] **Step 3:** Commit `feat(research): BacktestWorker respects universe_by_date`

### Task 8: trend lane config + runner wire-up

**Files:**
- Modify: `config/research/lanes/trend/lane.yaml`
- Modify: `config/research/lanes/trend/grid.yaml`
- Modify: `packages/ck-research/src/ck_research/runner.py`

- [ ] **Step 1:** lane.yaml universe block (top_n 800, rolling_weekly true)

- [ ] **Step 2:** grid.yaml window 2020-01-01 → 2026-06-12, remove fixed symbols

- [ ] **Step 3:** runner calls `prepare_rolling_liquidity_backtest_cached` before grid when configured

- [ ] **Step 4:** Smoke: `ck-research run --lane trend` on migrated SSD (may take hours — document expected runtime)

- [ ] **Step 5:** Commit `feat(research): trend lane rolling Top800 2020-2026`

### Task 9: validate audit on run

- [ ] **Step 1:** `ck-validate audit --lane trend --run-id <latest>`

- [ ] **Step 2:** Commit config if audit thresholds need tuning

---

## Wave W3 — Sim + market + web E2E

### Task 10: uv sync + CLI entry points

- [ ] **Step 1:** `uv sync` in repo root

- [ ] **Step 2:** Verify `ck-data`, `ck-research`, `ck-web`, `ck-sim`, `ck-market` in `.venv/bin`

### Task 11: market + sim loop

- [ ] **Step 1:** `ck-market feed` → `runtime/market/quotes.json`

- [ ] **Step 2:** `ck-sim score --account trend_main` → `ck-sim run --account trend_main`

- [ ] **Step 3:** Acceptance test with mocked quotes optional

### Task 12: web verification

- [ ] **Step 1:** `ck-web --port 8787`

- [ ] **Step 2:** Manual check `/`, `/research`, `/compare`, `/sim`

- [ ] **Step 3:** Commit any web API fixes if run list empty

---

## Wave W4 — Valuation incremental

### Task 13: port valuation backfill

**Files:**
- Create: `packages/ck-data/src/ck_data/valuation_backfill.py`
- Create: `packages/ck-data/scripts/_fetch_valuation_batch.py` (or under ck_data)
- Modify: `packages/ck-data/src/ck_data/__main__.py`
- Create: `packages/ck-data/tests/test_valuation_backfill.py`

- [ ] **Step 1:** Port batch worker + backfill loop from quant-engine; target `warehouse/valuation/`

- [ ] **Step 2:** `ck-data backfill --domain valuation --start ... --end ...`

- [ ] **Step 3:** Commit `feat(ck-data): valuation backfill from Baostock`

### Task 14: watchdog + launchd

**Files:**
- Create: `scripts/valuation_watchdog.py`
- Create: `deploy/launchd/com.ckplatform.valuation.plist`

- [ ] **Step 1:** Port watchdog heartbeat logic

- [ ] **Step 2:** Document in `docs/operations/scheduling.md`

- [ ] **Step 3:** Commit `ops: valuation fetch watchdog`

---

## Acceptance

- [ ] `bash scripts/ci.sh` — all tests pass
- [ ] `ck-data status` on ck-platform-data SSD
- [ ] trend grid run completes with rolling 800
- [ ] audit PASS or documented WARN
- [ ] web + sim smoke OK

---

## Plan self-review (spec coverage)

| Spec § | Task |
|--------|------|
| §1 migrate | Tasks 1–2, 5 |
| §2 rolling Top800 | Tasks 6–8 |
| §3 E2E | Tasks 9–12 |
| §4 valuation | Tasks 13–14 |
| §5 bootstrap | Task 3 |
| calendar W1 | Task 4 |
| Tushare defer | N/A |
| W5 sector lanes | Out of scope |

No TBD placeholders in task steps above.
