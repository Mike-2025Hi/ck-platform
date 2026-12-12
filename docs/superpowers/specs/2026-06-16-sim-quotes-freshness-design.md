# Sim quotes freshness guard — design

**Date:** 2026-06-16  
**Status:** Approved (2026-06-16)  
**Depends on:** S16 sim automation, ck-market Tencent feed, `2026-06-15-sim-automation-design.md`  
**Problem:** 2026-06-16 sim bought at 09:30 using overnight `quotes.json` because `ck-market feed` was not running; buy prices fell outside intraday H/L.

---

## 1. Problem recap

| # | Issue | Root cause | Current state |
|---|--------|------------|---------------|
| 1 | Market feed absent at open | launchd wrapper passed removed `--config` → exit 2 | Fixed in `f25a46b`; sim/market still start independently |
| 2 | Stale quotes used for execution | `SimEngine.run_once` reads `quotes.json` with no freshness check | Buys used Jun 12–15 snapshot prices |

**Invariant (unchanged):** Execution prices come from Tencent tick via `runtime/market/quotes.json` (`ask1`/`bid1`). Warehouse bars are for scoring only.

**Layer rule:** `ck-sim` must **not** import `ck-market`. Refresh via **subprocess** `ck-market feed --once` or rely on running feed process writing the file.

---

## 2. Goal

Before any sim action that uses live prices (signal buy/sell, stop-loss, take-profit):

1. **Prefer refresh (B):** If quotes are stale, run `ck-market feed --once` in a subprocess and poll until fresh (≤ `quotes_refresh_timeout_sec`, default **30s**).
2. **Fallback skip (A):** If still stale after timeout, **skip all price-dependent trades** this cycle; log `WARN`; do **not** set `last_signal_buy_date` / `last_signal_sell_date`.
3. **Defense in depth:** `SimEngine.run_once` re-checks freshness before executing (covers manual `ck-sim run` and supervisor-only paths).

Continuous intraday updates remain **`ck-market feed`** (launchd / `ensure_trading_services`). Session one-shot refresh is a **backup**, not a replacement.

---

## 3. Freshness definition

New helper in **`ck-contracts`** (shared, no layer violation):

```python
def is_quotes_fresh(
    payload: dict,
    *,
    now: datetime,
    max_age_sec: int = 120,
    require_today: bool = True,
) -> tuple[bool, str]:
    ...
```

**Fresh when all hold:**

| Check | Rule |
|-------|------|
| File exists | `quotes.json` readable, `quotes` non-empty |
| Age | `updated_at` (UTC ISO) ≤ `max_age_sec` old |
| Trading day | If `require_today` and `is_session_open(now)`: `updated_at` local calendar date == today |

**Not in v1:** Per-symbol `update_time` validation (add later if file-level checks prove insufficient).

Config in `config/sim/scoring.yaml` (session) with defaults in `config/sim/defaults.yaml`:

```yaml
quotes_max_age_sec: 120
quotes_refresh_timeout_sec: 30
```

---

## 4. Architecture

```text
ck-sim session loop (each iteration, session open)
  │
  ├─ score-batch (unchanged)
  │
  ├─ ensure_fresh_quotes()          ← NEW (ck_sim/quotes_guard.py)
  │     ├─ read quotes.json
  │     ├─ if fresh → ok
  │     ├─ else subprocess: ck-market feed --once
  │     ├─ poll every 2s until fresh or timeout
  │     └─ on timeout → stale flag (WARN)
  │
  ├─ optional: kickstart market daemon (subprocess launchctl) if not running
  │     └─ best-effort; failure does not block sim
  │
  └─ run_supervisor → SimEngine.run_once
        └─ if quotes stale → skip SL/TP + signal trades (WARN)
```

### 4.1 `ensure_fresh_quotes` (ck-sim)

- Reads config from `load_scoring_config()`.
- Subprocess: `{CK_PLATFORM_ROOT}/.venv/bin/ck-market feed --once` with inherited `CK_SSD_ROOT`, `CK_LOCAL_ROOT`, `cwd=CK_PLATFORM_ROOT`.
- Subprocess timeout: **120s** (800-symbol fetch); outer wait loop: **30s** default.
- Returns `True` if fresh after refresh/wait, else `False`.
- Logs: `quotes stale (reason); refreshing via ck-market feed --once` / `quotes still stale after 30s — skipping price-dependent trades`.

### 4.2 `SimEngine.run_once` (defense in depth)

At top of session-open path (after `_load_quotes`):

- Call `is_quotes_fresh` on loaded payload.
- If not fresh: log `WARN`, skip stop-loss, take-profit, and signal buy/sell blocks; still `acct.save()`; return 0.
- Does **not** attempt subprocess refresh here (session already tried).

### 4.3 Market daemon kickstart (issue #1 reinforcement)

After successful refresh (or if quotes already fresh), **best-effort**:

```bash
launchctl kickstart -k "gui/$UID/com.ckplatform.market"
```

Only when `is_session_open` and `pgrep` shows no feed process. Failure logged at DEBUG; no crash.

This keeps continuous 5s refresh without making sim depend on market being up first.

---

## 5. Behaviour matrix

| Quotes state | Session refresh | Engine this cycle |
|--------------|-----------------|-------------------|
| Fresh | Skip subprocess | Normal SL/TP + signals |
| Stale → refresh OK | subprocess `--once` | Normal |
| Stale → timeout | WARN, no refresh success | Skip all price-dependent trades |
| Outside session | N/A (session skips iteration) | Already returns early |

**`last_signal_buy_date`:** Only set when ≥1 signal buy executed (unchanged). Stale skip does not mark the day as bought.

---

## 6. Out of scope (Phase 1)

- Sim importing `ck-market` Python modules
- Blocking session until launchd market job succeeds
- Rewriting launchd to single combined sim+market process
- Per-symbol `update_time` audit in engine
- Retroactive correction of 2026-06-16 trades

---

## 7. Testing

| Test | Package |
|------|---------|
| `is_quotes_fresh` age + today rules | `ck-contracts` |
| Stale payload → not fresh | `ck-contracts` |
| `ensure_fresh_quotes` mocks subprocess success → fresh | `ck-sim` |
| Timeout → returns False, logs WARN | `ck-sim` |
| `run_once` with stale quotes → no trades, no date markers | `ck-sim` |
| Existing rebalance/trading_rules tests still pass | `ck-sim` |

---

## 8. Docs / ops

- Update `docs/OPERATIONS.md` and `docs/operations/scheduling.md`: session refresh behaviour, config keys.
- Note: `f25a46b` market launchd fix remains required for continuous feed; freshness guard is the second line of defense.

---

## 9. Recommendation summary

**Chosen approach:** B (subprocess `feed --once`) + A (skip on timeout), plus best-effort market daemon kickstart.

**Why not wait-only (C):** Sim would stall up to 30s with no progress if market never starts; B actively fixes quotes.

**Why not skip-only (A):** Misses the common case where market is simply late by one cycle; one-shot refresh is cheap.

---

## 10. Approval

- [x] User approves this spec → proceed to implementation plan (`ck-platform-writing-plans`)
