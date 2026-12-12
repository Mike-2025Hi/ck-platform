# Sim automation — intraday scheduling + quant weekly rules

**Date:** 2026-06-15  
**Status:** Approved (2026-06-15)  
**Depends on:** S12 watch-market, S13 tier1-aroon sim, platform spec §16  
**Goal:** Trading-day automatic sim (score-batch → run) independent of ck-web; web start may optionally ensure services are up.

---

## 1. Problem

Today:

- `serve_web.sh` runs one-shot `score-batch` + `refresh --tracked`, then `exec uvicorn` — **no** intraday sim or market feed loop.
- `ck-sim supervisor` is a one-shot CLI (`run_once()` per account, then exit).
- `deploy/launchd/` has ingest / market / valuation templates but **no sim plist**; none are installed on the dev Mac.
- `trend_main` uses ISO-week `_should_rebalance`, which **differs** from quant-engine trend weekly (daily buy, Monday sell).

User requirements (confirmed):

| # | Requirement |
|---|-------------|
| R1 | Mac on and awake 09:00–15:30 on trading days |
| R2 | Phase 1: align `trend_main` engine with quant weekly rules + stop/take-profit |
| R3 | `ck-sim run` only after each `score-batch` (30 min cycle) |
| R4 | Stop-loss -8% / take-profit +15% (quant `settings.yaml` defaults) |
| R5 | Starting web **may** ensure sim + market are running; **web crash must not stop sim** |
| R6 | First account `trend_main`; future per-account `trading_rules` |

---

## 2. Architecture

### 2.1 Process model

```text
┌─ OS scheduling (primary) ─────────────────────────────────────────┐
│  01:30  ck-data ingest                                          │
│  09:14  ck-market feed        (session loop, 5s quotes)         │
│  09:14  ck-sim session        (30min: score-batch → supervisor) │
│  15:05  feed + session exit                                     │
└─────────────────────────────────────────────────────────────────┘
         │                              │
         ▼                              ▼
  runtime/market/quotes.json    runtime/scores/*/rankings.json
         │                              │
         └──────────┬───────────────────┘
                    ▼
            ck-sim run (per account)
                    ▼
            runtime/sim/*/account.json

┌─ Convenience (secondary) ───────────────────────────────────────┐
│  serve_web.sh → ensure_trading_services.sh (idempotent) → web    │
└─────────────────────────────────────────────────────────────────┘
```

**Invariant:** ck-web reads runtime files only. No import of `ck-sim` / `ck-market` in web lifespan for scheduling.

### 2.2 Coupling rules

| Relationship | Allowed | Forbidden |
|--------------|---------|-----------|
| launchd → sim / market | ✅ | — |
| serve_web → ensure script → sim / market | ✅ (detached / launchctl) | uvicorn child process |
| web alive → sim alive | — | ❌ hard dependency |
| sim alive → web alive | — | ❌ not required |

**Trigger coupling, lifecycle decoupling:** web may *start* services if missing; web exit does *not* stop them.

---

## 3. Engine — quant weekly alignment

Port semantics from `quant_engine/sim_trading/engine.py` → `should_run_signal_trades` into `ck_sim/engine.py`.

### 3.1 `rebalance_freq: weekly` (alias `trading_rules: weekly_quant`)

| Action | When allowed |
|--------|--------------|
| Signal **buy** | Each trading day at most once (`last_signal_buy_date != today`) |
| Signal **sell** / rebalance eval | **Monday only**, at most once (`last_signal_sell_date != today` and `weekday == 0`) |
| Stop-loss / take-profit | Every cycle during session (ignore weekly gate) |

Remove ISO-week `_should_rebalance()`.

### 3.2 Account config (`config/sim/accounts/trend_main.yaml`)

```yaml
rebalance_freq: weekly
trading_rules: weekly_quant    # future: intraday | daily_quant | ...
stop_loss_pct: -8.0
take_profit_pct: 15.0
max_positions: 8
buy_score_min: 80
sell_score_max: 30
# ... existing factors / universe unchanged
```

### 3.3 `account.json` persistence

Add (or clarify) fields:

```json
{
  "last_signal_buy_date": "2026-06-16",
  "last_signal_sell_date": "2026-06-16",
  "positions": { "...": { "buy_date": "...", "avg_cost": 0, "shares": 0 } }
}
```

Migrate: if only `last_rebalance_date` exists, treat as both sell/buy markers on first run after upgrade.

### 3.4 Non-trading session

Outside 09:30–11:30 / 13:00–15:00 (reuse `ck_market.feed.is_session_open` logic or shared helper in `ck-contracts`):

- Skip signal buy/sell
- Update position mark-to-market from `quotes.json` if available
- Stop/take-profit: skip (no live quotes) or use last quote with log WARN — **decision: skip outside session**

### 3.5 Out of scope (Phase 1)

- ST / *ST forced liquidation (quant has; ck-sim deferred)
- `sold_today_by_signal` anti-rebuy same day (quant has; optional Phase 2)
- Per-account non-weekly rules beyond `weekly_quant` stub

---

## 4. `ck-sim session` CLI

### 4.1 Command

```bash
ck-sim session [--config config/sim/scoring.yaml] [--once]
```

Behavior:

1. Read `interval_min` (default 30) from `config/sim/scoring.yaml`.
2. Loop until local time ≥ 15:05 or SIGTERM:
   - If `is_session_open()` OR first iteration after launchd 09:14 warmup:
     - `score-batch --all`
     - `supervisor` (all accounts from `config/sim/accounts/*.yaml`)
   - Else: log debug, skip trading steps
   - Sleep `interval_min * 60` seconds
3. `--once`: single score-batch + supervisor iteration, then exit (for tests / manual).

Logs: `${CK_SSD_ROOT}/logs/sim/session.log` via `setup_service_logging("sim")`.

### 4.2 `supervisor` unchanged role

`ck-sim supervisor` remains one-shot multi-account executor. `session` is the scheduler.

---

## 5. Market feed session wrapper

Revise `deploy/launchd/com.ckplatform.market.plist` to invoke a wrapper:

```bash
scripts/market_session.sh
```

Wrapper:

1. Start `ck-market feed` in background (or exec with internal loop).
2. Parent waits until 15:05 local, sends SIGTERM to feed, exits.

Alternative (simpler): rely on `ck-market feed` + `respect_session: true` and add **session end exit** inside `run_feed()` when time ≥ 15:05 — prefer **wrapper script** to avoid changing feed semantics for manual `feed` runs.

---

## 6. Web convenience start

### 6.1 `scripts/ensure_trading_services.sh`

Idempotent:

```bash
# Pseudocode
if trading_day && time in [09:00, 15:30]:
  if ! pgrep -f "ck_market.*feed": start market_session or launchctl kickstart
  if ! pgrep -f "ck_sim.*session": start ck-sim session detached
fi
```

Start method (pick one, implement both paths):

1. **Preferred:** `launchctl kickstart -k gui/$UID/com.ckplatform.{market,sim}` if plists loaded.
2. **Fallback:** `nohup .venv/bin/ck-sim session >> logs/sim/ensure.log 2>&1 & disown` (same for market).

### 6.2 `serve_web.sh` change

Before `exec uvicorn`:

```bash
if [[ "${SKIP_TRADING_SERVICES:-0}" != "1" ]]; then
  bash "$ROOT/scripts/ensure_trading_services.sh"
fi
```

Existing `SKIP_SCORE` / `SKIP_REFRESH` unchanged.  
`SKIP_TRADING_SERVICES=1` → web-only dashboard.

### 6.3 Explicit non-goals

- Do **not** stop sim/market when web exits or Ctrl+C uvicorn.
- Do **not** add sim/market spawn inside `ck_web.app.lifespan` (except existing fire-and-forget logd).

---

## 7. launchd deployment

### 7.1 New / updated plists

| Label | Start | Command |
|-------|-------|---------|
| `com.ckplatform.ingest` | 01:30 daily | `ck-data ingest` (existing) |
| `com.ckplatform.valuation` | 02:00 daily | `valuation_watchdog.py` (existing) |
| `com.ckplatform.market` | 09:14 Mon–Fri | `scripts/market_session.sh` |
| `com.ckplatform.sim` | 09:14 Mon–Fri | `ck-sim session` |

Environment: `CK_SSD_ROOT`, `CK_LOCAL_ROOT`, `CK_PLATFORM_ROOT` in each plist.

Stdout/stderr → `${CK_SSD_ROOT}/logs/{market,sim}/launchd.*.log`.

### 7.2 Install scripts

```bash
bash scripts/install_launchd.sh    # cp plists, substitute paths, launchctl load
bash scripts/uninstall_launchd.sh
```

Update `docs/operations/scheduling.md` and `docs/OPERATIONS.md`.

---

## 8. Data dependencies

| Step | Reads | Writes |
|------|-------|--------|
| ingest (night) | Baostock | `warehouse/daily/` |
| score-batch | warehouse, account universe | `scores/{id}/rankings.json`, versions |
| market feed | tracked symbols | `market/quotes.json`, versions |
| sim run | rankings, quotes, account | `sim/{id}/account.json`, trades, versions |

**Pre-flight:** if `rankings.json` empty, supervisor logs WARN and returns 1 for that account (existing behavior).

---

## 9. Testing & acceptance

| ID | Scenario | Pass |
|----|----------|------|
| SIM-A1 | `ck-sim session --once` | score-batch then supervisor; ordered logs |
| SIM-A2 | weekly, Tuesday, in session | buys allowed; signal sells skipped |
| SIM-A3 | weekly, Monday, in session | buys + signal sells allowed |
| SIM-A4 | position PnL ≤ -8% | stop-loss sell regardless of weekday |
| SIM-A5 | position PnL ≥ +15% | take-profit sell |
| SIM-A6 | `serve_web.sh` during session | ensure starts sim+market if down |
| SIM-A7 | kill uvicorn | sim+market PIDs still alive |
| SIM-A8 | `SKIP_TRADING_SERVICES=1` | web only, no new sim/market PIDs |
| SIM-A9 | weekend `ck-sim session --once` | no trades; clean exit |

Run `bash scripts/ci.sh` green after implementation.

---

## 10. Risks

| Risk | Mitigation |
|------|------------|
| Duplicate sim/market if ensure + launchd both fire | pidfile or pgrep check in ensure script |
| Sunday `last_rebalance` set incorrectly | only update signal dates when session open and action attempted |
| score-batch 30min slow blocks run | acceptable; run immediately after batch completes |
| Machine sleep | out of scope (user chose always-on); document in ops |

---

## 11. Implementation order

1. Engine: `weekly_quant` + stop/take-profit + account fields + tests  
2. `ck-sim session` + tests  
3. `market_session.sh` + plist update  
4. `com.ckplatform.sim.plist` + install scripts + docs  
5. `ensure_trading_services.sh` + `serve_web.sh` hook + acceptance SIM-A6/A7  

---

## 12. References

- quant-engine: `quant_engine/sim_trading/engine.py` (`should_run_signal_trades`, stop/take-profit)
- ck-platform: `docs/superpowers/specs/2026-06-14-tier1-aroon-sim-design.md` §5.4
- ck-platform: `docs/superpowers/specs/2026-06-13-platform-decouple-design.md` §16.3–16.4
