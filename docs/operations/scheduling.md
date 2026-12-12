# Scheduling (ingest + market + sim)

Nightly ingest and intraday market feed + sim session run **outside** `ck-web`. Web only reads warehouse metadata and quote snapshots.

## Prerequisites

- External SSD mounted at `CK_SSD_ROOT` (default `/Volumes/OWC4T/ck-platform-data`)
- `ck-platform` venv with `ck-data` / `ck-market` / `ck-sim` installed
- `CK_LOCAL_ROOT=runtime` for refresh manifests and market quotes

## Install launchd agents

Use the install script (substitutes `CK_PLATFORM_ROOT` and `CK_SSD_ROOT`):

```bash
bash scripts/install_launchd.sh
```

Or manually:

1. Edit plist paths if your repo or SSD mount differs.
2. Copy templates to LaunchAgents and substitute paths.
3. Load with `launchctl load`.

Uninstall:

```bash
bash scripts/uninstall_launchd.sh
```

## Schedule

| Job | Time | Process name (Activity Monitor) | Entry script |
|-----|------|--------------------------------|--------------|
| Ingest | 01:30 daily | `ckplatform-ingest` | `scripts/launchd/ckplatform-ingest` |
| Market feed | 09:14 / 09:30 / 10:00 / 13:00 (weekdays) | `ckplatform-market` | `scripts/launchd/ckplatform-market` |
| Sim session | 09:14 / 09:30 / 10:00 / 13:00 (weekdays) | `ckplatform-sim` | `scripts/launchd/ckplatform-sim` |
| Valuation backfill | 02:00 daily | `ckplatform-valuation` | `scripts/launchd/ckplatform-valuation` |

Ingest reads `runtime/ingest/last_refresh.json` on start. If the machine was off, `catch_up_on_start: true` in `config/data/ingest.yaml` drives incremental catch-up (not full rebuild).

## Web convenience

`scripts/serve_web.sh` calls `scripts/ensure_trading_services.sh` before starting ck-web (unless `SKIP_TRADING_SERVICES=1`). Sim and market processes are detached — killing uvicorn does not stop them.

Wrapper scripts skip weekends and duplicate launches (singleton guard). Missed triggers while asleep are partially covered by later calendar times (e.g. wake after 09:14 still starts at 09:30).

## Logs

- Service logs: `${CK_SSD_ROOT}/logs/` (ingest, market, sim, valuation)
- launchd wrapper stdout/stderr: `${CK_SSD_ROOT}/logs/<service>/launchd.{stdout,stderr}.log` — redirected inside wrapper scripts, not via plist (plist log paths cause EX_CONFIG when launchd cannot open them)
- If SSD log paths are not writable, wrappers print a warning and continue without redirect
- Sim session refreshes stale quotes via `ck-market feed --once` before supervisor; stale skip config in `config/sim/defaults.yaml`

## Verify

```bash
.venv/bin/ck-data status --json
launchctl list | grep ckplatform
```

Expect `last_success_date`, `warehouse_snapshot_id`, and `latest_trade_date` to update after a successful ingest.

## Uninstall

```bash
bash scripts/uninstall_launchd.sh
```
