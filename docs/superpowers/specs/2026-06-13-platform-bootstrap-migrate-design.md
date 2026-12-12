# ck-platform Bootstrap: Migrate from quant-engine + E2E Run

**Date:** 2026-06-13  
**Status:** Approved  
**Scope:** Full platform runnable on dedicated SSD; no modification to quant-engine source data.

## Goals

1. Web dashboard shows research runs, compare, sim accounts.
2. Sim trading runs against live quotes snapshot + warehouse-backed scores.
3. Network layer: nightly incremental ingest (post-bootstrap); market feed for sim.
4. Backtest: trend lane grid **2020-01-01 → latest**, **rolling weekly liquidity Top 800**.
5. Data on **`CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data`** with ck-platform `manifest.json` (read-only copy from quant-engine).
6. Wire incomplete items except Tushare live fundamentals.
7. Valuation (PE/PB/PS): migrate existing partitions; port incremental backfill + watchdog from quant-engine.

## Non-Goals

- Modifying `/Volumes/OWC4T/quant-data` or `quant-engine/data/` in place (read-only sources).
- Tushare Pro live ingest (deferred until `TUSHARE_TOKEN`).
- Buyer flow ingest wiring (no factor consumers yet).
- Sector rotation / 龙头 lane (Phase W5 after bootstrap).

## Architecture

```mermaid
flowchart TB
  subgraph sources [Read-only sources]
    QE_D[quant-engine/data/warehouse/daily]
    QE_V[quant-engine/data/warehouse/valuation]
    SSD_A[quant-data/warehouse/archive/daily_pre2020]
  end
  subgraph target [CK_SSD_ROOT ck-platform-data]
    WH_D[warehouse/daily]
    WH_V[warehouse/valuation]
    WH_A[warehouse/archive/daily_pre2020]
    MAN[warehouse/manifest.json]
  end
  subgraph runtime [CK_LOCAL_ROOT runtime]
    LR[last_refresh.json]
    UC[universe_cache]
    BT[backtest/runs]
  end
  QE_D --> MIG[ck-data migrate]
  QE_V --> MIG
  SSD_A --> MIG
  MIG --> WH_D
  MIG --> WH_V
  MIG --> WH_A
  MIG --> MAN
  MIG --> LR
  WH_D --> RES[ck-research rolling Top800]
  WH_V --> RES
  WH_A --> RES
  RES --> BT
  BT --> VAL[ck-validate audit]
  WH_D --> SIM[ck-sim score/run]
  MKT[ck-market feed] --> SIM
  BT --> WEB[ck-web]
  SIM --> WEB
```

## §1 Data migration

### Source → target mapping

| Source | Target under `ck-platform-data/warehouse/` |
|--------|---------------------------------------------|
| `~/Projects/quant-engine/data/warehouse/daily/` | `daily/{year}/{mm}.parquet` |
| `~/Projects/quant-engine/data/warehouse/valuation/` | `valuation/{year}/{mm}.parquet` |
| `/Volumes/OWC4T/quant-data/warehouse/archive/daily_pre2020/` | `archive/daily_pre2020/{year}/{mm}.parquet` |

`WarehouseReader.load_daily_extended()` already merges archive (pre-2020) with daily (post-2020) at `ARCHIVE_CUTOFF = 2020-01-01`.

### CLI: `ck-data migrate`

```
ck-data migrate \
  --from-quant-engine ~/Projects/quant-engine \
  --from-archive /Volumes/OWC4T/quant-data/warehouse/archive/daily_pre2020 \
  --domains daily,valuation,archive \
  [--dry-run] [--yes] [--resume]
```

**Behavior:**

1. Copy partition files (rsync-style); skip identical files when `--resume`.
2. Validate required columns per domain; emit column mapping if names differ (`pe_ttm` vs `peTTM` etc.).
3. Sample partitions (configurable rate): if L1 columns missing (`_is_st`, `_limit_status`), queue for optional `--reprocess-cleaner` pass.
4. Write `warehouse/manifest.json` record: `type: migrate`, `domain_row_counts`, `warehouse_snapshot_id`.
5. Write `runtime/ingest/last_refresh.json` from max trading date in daily partitions.

**Post-migrate:** `ck-data ingest` runs **incremental** Baostock only for new dates; `trading_calendar` wired in ingest `resolve_date_range()`.

## §2 Rolling universe Top 800

Port from `quant_engine/auto_research/universe.py`:

- `build_rolling_universe_map`
- `prepare_rolling_liquidity_backtest_cached`
- `universe_for_date` (as-of rebalance lookup)

**ck-research changes:**

- Extend `BacktestWorker` to accept `universe_by_date: dict[Timestamp, list[str]]` and filter signals per date.
- Extend `select_universe` / lane config with `rolling_weekly`, `mode: liquidity_top`, `top_n: 800`, `lookback_days`, `min_avg_amount`, `min_list_days`.
- Cache under `${CK_LOCAL_ROOT}/research/lanes/{lane_id}/universe_cache/`.

**Config (trend lane):**

```yaml
# config/research/lanes/trend/lane.yaml
universe:
  mode: liquidity_top
  top_n: 800
  rolling_weekly: true
  lookback_days: 120
  min_avg_amount: 5000000
  min_list_days: 40
  exclude_st: true
```

```yaml
# config/research/lanes/trend/grid.yaml
window:
  start: "2020-01-01"
  end: "2026-06-12"   # or latest closed trading day at run time
# remove fixed symbols: [] — universe from rolling map
```

## §3 E2E operational sequence

After migrate + `uv sync`:

```bash
export CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data
export CK_LOCAL_ROOT=./runtime

ck-data status
ck-research run --lane trend --mode grid_baseline
ck-validate audit --lane trend --run-id <id>
ck-market feed
ck-sim score --account trend_main && ck-sim run --account trend_main
ck-web --port 8787
```

**Also in W1:** wire `trading_calendar` into `pipeline.resolve_date_range()` and `lane.preflight_data()` (Task 28).

## §4 Valuation domain

**W1:** migrate copies existing valuation partitions.

**W2:** port quant-engine scripts into ck-data:

| quant-engine | ck-platform |
|--------------|-------------|
| `scripts/backfill_valuation.py` | `ck-data backfill --domain valuation` or subcommand |
| `scripts/_fetch_valuation_batch.py` | `ck_data/valuation_fetch.py` |
| `scripts/valuation_fetch_watchdog.py` | `scripts/valuation_watchdog.py` + launchd template |

Progress: `runtime/ingest/valuation_fetch_progress.json`.  
Incremental only after migrate; no full-market re-fetch unless `--full`.

## §5 Environment & bootstrap

- Update `config/env/.env.example`: `CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data`.
- Add `scripts/bootstrap_platform.sh`: create dirs, run migrate (if empty), status, optional smoke pytest tag.
- Document in `docs/OPERATIONS.md` §「Migration from quant-engine».

## Error handling

| Failure | Response |
|---------|----------|
| Source path missing | Fail fast with explicit path in error |
| SSD not mounted | `StoragePaths.ensure_ssd_mounted()` exit 1 |
| Schema mismatch | Report domain + file; do not partial-write manifest |
| Migrate interrupted | `--resume` skips existing identical files |
| Grid with empty warehouse | preflight fails with「run migrate / ingest」 |

## Testing

| Test | Purpose |
|------|---------|
| `test_migrate_dry_run` | Validates copy plan without writes |
| `test_migrate_manifest` | manifest + last_refresh after fake small copy |
| `test_rolling_universe_snapshot` | Compare Top800 week map vs quant-engine fixture |
| `test_backtest_worker_universe_by_date` | Signals respect weekly pool |
| Acceptance `test_bootstrap_smoke` | migrate fixture → mini grid → audit PASS |

## Wave delivery

| Wave | Deliverable |
|------|-------------|
| W0 | SSD scaffold, `ck-data migrate`, manifest, bootstrap script, `.env.example` |
| W1 | migrate run on real data, calendar → ingest, status verified |
| W2 | rolling Top800 + trend 2020–2026 grid + audit |
| W3 | market feed + sim + web E2E |
| W4 | valuation incremental + watchdog + launchd |
| W5 | sector / 龙头 lanes (optional) |

## References

- quant-engine: `data/warehouse/`, `auto_research/universe.py`, `scripts/backfill_valuation.py`
- ck-platform: `Warehouse.load_daily_extended`, `packages/ck-research/universe.py`
- Plan Task 28 (R-04 calendar), Task 38 (R-16 fundamentals — Baostock path)
