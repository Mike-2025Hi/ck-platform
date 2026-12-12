# ck-platform operations

## Processes

| Service | Command | Schedule |
|---------|---------|----------|
| Ingest | `ck-data ingest` | launchd nightly (see `deploy/launchd/`) |
| Market feed | `scripts/market_session.sh` | launchd 09:14 Mon–Fri until 15:05 |
| Sim session | `ck-sim session` | launchd 09:14 Mon–Fri until 15:05 |
| Log daemon | `ck-logd serve` | Web attach or launchd |
| Web | `ck-web --port 8787` | manual / `serve_web.sh` |
| Sim supervisor | `ck-sim supervisor` | one-shot (called by session loop) |

## Environment

Copy `config/env/.env.example` or export:

```bash
export CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data
export CK_LOCAL_ROOT=./runtime
```

`CK_SSD_ROOT` holds warehouse, backtest, audit, and logs on the external SSD.  
`CK_LOCAL_ROOT` (default `./runtime`) holds ingest progress, IPC, and other local state under the repo.

## Migration from quant-engine

One-shot bootstrap creates the SSD layout and copies existing warehouse partitions from quant-engine (read-only). Default sources:

| Variable | Default |
|----------|---------|
| `FROM_QUANT_ENGINE` | `~/Projects/quant-engine` |
| `FROM_ARCHIVE` | `/Volumes/OWC4T/quant-data/warehouse/archive/daily_pre2020` |

From the repo root:

```bash
# Plan only (no file copies)
DRY_RUN=1 bash scripts/bootstrap_platform.sh

# Full bootstrap: mkdir → migrate dry-run → migrate --yes → status
bash scripts/bootstrap_platform.sh

# Create directories only (no migrate)
SKIP_MIGRATE=1 bash scripts/bootstrap_platform.sh
```

The script sets `CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data` and `CK_LOCAL_ROOT=./runtime`, creates `warehouse/daily`, `warehouse/valuation`, `warehouse/archive/daily_pre2020`, `backtest`, `audit`, and `logs`, then runs:

```bash
ck-data migrate \
  --from-quant-engine ~/Projects/quant-engine \
  --from-archive /Volumes/OWC4T/quant-data/warehouse/archive/daily_pre2020 \
  --domains daily,valuation,archive
```

After migration, use incremental ingest for new dates:

```bash
ck-data ingest
ck-data status
```

### Ingest universe (full A)

`config/data/ingest.yaml` must use Baostock full universe — **not** a stub symbol list:

```yaml
universe:
  source: baostock
```

Nightly `ck-data ingest` then updates all listed A-share symbols. If rankings show only tens of stocks, check:

1. `runtime/ingest/last_refresh.json` — may be ahead of actual warehouse coverage
2. `ck-data status` — latest trade date vs symbol count on that date
3. Repair gaps:

```bash
bash scripts/backfill_daily_full_a.sh
# or explicit range:
bash scripts/backfill_daily_full_a.sh 2026-06-08 2026-06-13
RESET_REFRESH=1 bash scripts/backfill_daily_full_a.sh
```

`deploy/launchd/com.ckplatform.ingest.plist` must set `CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data` (same as ops env).

## Mac memory guidance

- Default `workers: 1` in `config/research/defaults.yaml`.
- Run one research lane per terminal when memory constrained.
- Use `ck-data status` before long grid jobs.

## Verification

```bash
bash scripts/ci.sh
uv run pytest tests/acceptance -v
```

## Release

Wave 0 + RB1–RB3 must pass before tagging `v0.1.0`.

## Watch-market workflow (S12)

Replace S11 full-A watchlist with strategy Top 800 + custom watch pool. Data flows through `runtime/versions.json`; ck-web reads snapshots only.

```bash
export CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data
export CK_LOCAL_ROOT=./runtime

# Batch score all sim accounts (writes rankings.json, latest.parquet)
ck-sim score-batch --all

# Refresh quotes for tracked symbols (watchlists + rankings Top 800)
ck-market refresh --tracked

# Manage personal watchlist
ck-market watchlist add 600519.SH
ck-market watchlist list

# Start trade dashboard (score-batch + refresh + ck-web)
bash scripts/serve_trade.sh
# open http://127.0.0.1:8787/trade
```

Skip score or refresh for faster restarts:

```bash
SKIP_SCORE=1 SKIP_REFRESH=1 bash scripts/serve_trade.sh
```

Scheduling: install launchd agents with `bash scripts/install_launchd.sh` — runs `ck-sim session` (30 min score-batch → supervisor) and `ck-market feed` intraday. Calendar triggers at 09:14 / 09:30 / 10:00 / 13:00 (weekday skip + singleton guard in wrapper scripts). Launchd plists omit `StandardOutPath`/`StandardErrorPath`; wrappers redirect to `${CK_SSD_ROOT}/logs/` and continue if SSD log paths are unavailable. Session calls `ensure_fresh_quotes` before supervisor (subprocess `ck-market feed --once`, skip trades if still stale). Config: `quotes_max_age_sec`, `quotes_refresh_timeout_sec` in `config/sim/defaults.yaml`. Web start via `serve_web.sh` optionally ensures services with `ensure_trading_services.sh` (`SKIP_TRADING_SERVICES=1` to disable).

## tier1-aroon-oos sim (S13)

Production-aligned sim strategy ported from quant-engine `tier1-aroon-oos`:

- **Factors:** `adx_14`, `vol_breakout_20`, `vol_price_trend`, `aroon_oscillator`
- **Universe:** liquidity Top 800 per account (`config/sim/accounts/trend_main.yaml`)
- **Scores:** percentile 0–100 from `score-batch`; weekly rebalance in `ck-sim run`

```bash
export CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data
export CK_LOCAL_ROOT=./runtime

ck-sim score-batch --account trend_main
ck-sim run --account trend_main
uv run python scripts/record_tier1_promotion.py   # one-time audit trail
bash scripts/serve_trade.sh
```

Tracked feed includes account universe symbols, watchlists, rankings, and open sim positions.

## Factor matrix materialize (S14 / R-08)

Long trend grids repeat the same factor formulas for every combo. Materialize precomputes the lane factor pool once; grid runs read the cache first and only compute on cache miss.

**Hybrid semantics:** materialize does not replace live computation entirely. Small smoke tests and unit tests still compute inline. Combo scoring (S2 percentile), trade simulation, and `ck-sim score-batch` remain independent.

Recommended workflow before a large grid:

```bash
export CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data
export CK_LOCAL_ROOT=./runtime

ck-data ingest && ck-data status
ck-research materialize --lane trend --factors auto \
  --start 2020-01-01 --end 2026-06-12
ck-research run --lane trend --mode grid_baseline
```

Cache layout:

```text
${CK_SSD_ROOT}/backtest/lanes/trend/factors/
  manifest.json    # warehouse_snapshot_id, factor_formula_hash, factor list
  matrix.parquet   # wide: date, symbol, <factor columns>
```

Set `materialize_before_grid: true` in `config/research/lanes/trend/grid.yaml` to warn when cache is stale. P4 final E2E uses `e2e_final.yaml` with `require_materialize: true`.

Refresh after ingest or factor pool changes:

```bash
ck-research materialize --lane trend --factors auto --start ... --end ... --refresh-factors
```

## Research web UI (S15)

Master-detail UI at `/research`; long jobs via `POST /api/research/jobs`. Full Alphalens tearsheet deferred to RUI-5 (spec §5.3).

## P4 trend E2E final (user-gated)

Do not run the full grid without preflight approval.

```bash
uv run python scripts/trend_e2e_preflight.py --lane trend
# user confirms combo count / period / universe
ck-research materialize --lane trend --factors auto --start 2025-01-01 --end 2026-06-12
ck-research run --lane trend --mode grid_baseline   # e2e_final wiring in P4 Step 2
uv run python scripts/trend_e2e_oos_eval.py --lane trend --train-run-id <id> --top-n 5
uv run python scripts/trend_e2e_verify.py --lane trend --train-run-id <id> --user-confirmed
```
