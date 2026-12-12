# Sim Automation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trading-day automatic sim (`score-batch` → `run`) and market feed via launchd, with quant weekly engine rules and optional web-triggered service ensure — all independent of ck-web lifecycle.

**Architecture:** `ck-contracts` adds shared session calendar helpers; `ck-sim` gets `session` scheduler + quant-aligned `engine`; `ck-market` feed unchanged except optional import of shared session helper; launchd plists + bash wrappers orchestrate processes. `ck-web` unchanged (read-only); `serve_web.sh` calls `ensure_trading_services.sh` only.

**Tech Stack:** Python 3.11+, uv workspace, ck-contracts, ck-sim, ck-market, bash, launchd, pytest.

**Spec:** `docs/superpowers/specs/2026-06-15-sim-automation-design.md` (§3–§9, acceptance SIM-A1–SIM-A9)

**Branch:** `feature/sim-automation` from `main`

---

## File map

| File | Responsibility |
|------|----------------|
| `packages/ck-contracts/src/ck_contracts/session.py` | `is_session_open`, `is_trading_weekday`, `session_should_exit` |
| `packages/ck-contracts/tests/test_session.py` | session calendar unit tests |
| `packages/ck-sim/src/ck_sim/trading_rules.py` | `should_run_signal_trades` (ported from quant) |
| `packages/ck-sim/src/ck_sim/engine.py` | weekly_quant buy/sell gates, stop/take-profit |
| `packages/ck-sim/src/ck_sim/account.py` | `last_signal_buy_date`, `last_signal_sell_date` |
| `packages/ck-sim/src/ck_sim/session.py` | `run_session()` loop |
| `packages/ck-sim/src/ck_sim/__main__.py` | `session` CLI |
| `packages/ck-sim/tests/test_trading_rules.py` | SIM-A2/A3 rule unit tests |
| `packages/ck-sim/tests/test_engine_rebalance.py` | update for weekly_quant semantics |
| `packages/ck-sim/tests/test_stop_take_profit.py` | SIM-A4/A5 |
| `packages/ck-sim/tests/test_session.py` | SIM-A1/A9 |
| `packages/ck-market/src/ck_market/feed.py` | delegate `is_session_open` to contracts |
| `config/sim/accounts/trend_main.yaml` | stop/take-profit + `trading_rules` |
| `scripts/market_session.sh` | feed wrapper until 15:05 |
| `scripts/ensure_trading_services.sh` | idempotent sim+market start |
| `scripts/install_launchd.sh` | cp + sed paths + launchctl load |
| `scripts/uninstall_launchd.sh` | launchctl unload + rm |
| `deploy/launchd/com.ckplatform.sim.plist` | 09:14 `ck-sim session` |
| `deploy/launchd/com.ckplatform.market.plist` | invoke `market_session.sh` |
| `scripts/serve_web.sh` | hook ensure_trading_services |
| `docs/operations/scheduling.md` | sim + ensure docs |
| `docs/OPERATIONS.md` | sim automation section |
| `docs/superpowers/memory/PROJECT.md` | S16 status |

---

### Task SIM-T1: Shared session helpers in ck-contracts

**Acceptance:** SIM-A9 partial; ck-sim and ck-market share calendar without cross-import.

**Files:**
- Create: `packages/ck-contracts/src/ck_contracts/session.py`
- Create: `packages/ck-contracts/tests/test_session.py`
- Modify: `packages/ck-market/src/ck_market/feed.py` (import from contracts)

- [ ] **Step 1: Write failing tests**

```bash
uv run pytest packages/ck-contracts/tests/test_session.py -v
```

```python
# packages/ck-contracts/tests/test_session.py
from datetime import datetime
from ck_contracts.session import is_session_open, is_trading_weekday, session_should_exit

def test_session_open_am():
    assert is_session_open(datetime(2026, 6, 15, 10, 0, 0))

def test_session_closed_lunch():
    assert not is_session_open(datetime(2026, 6, 15, 12, 0, 0))

def test_trading_weekday_mon():
    assert is_trading_weekday(datetime(2026, 6, 15, 10, 0, 0))

def test_not_trading_weekday_sun():
    assert not is_trading_weekday(datetime(2026, 6, 14, 10, 0, 0))

def test_session_should_exit_after_1505():
    assert session_should_exit(datetime(2026, 6, 15, 15, 5, 0))
```

- [ ] **Step 2: Implement `session.py`**

```python
# packages/ck-contracts/src/ck_contracts/session.py
from datetime import datetime, time

_AM_OPEN = time(9, 30)
_AM_CLOSE = time(11, 30)
_PM_OPEN = time(13, 0)
_PM_CLOSE = time(15, 0)
_SESSION_END = time(15, 5)

def is_trading_weekday(now: datetime | None = None) -> bool:
    ref = now or datetime.now()
    return ref.weekday() < 5

def is_session_open(now: datetime | None = None) -> bool:
    ref = now or datetime.now()
    if not is_trading_weekday(ref):
        return False
    t = ref.time()
    am = _AM_OPEN <= t <= _AM_CLOSE
    pm = _PM_OPEN <= t <= _PM_CLOSE
    return am or pm

def session_should_exit(now: datetime | None = None) -> bool:
    ref = now or datetime.now()
    return ref.time() >= _SESSION_END
```

- [ ] **Step 3: Update ck-market feed to use contracts**

Replace local `is_session_open` in `feed.py` with `from ck_contracts.session import is_session_open`.

- [ ] **Step 4: Run tests**

```bash
uv run pytest packages/ck-contracts/tests/test_session.py packages/ck-market/tests/ -v -k session
bash scripts/ci.sh
```

Expected: all pass.

---

### Task SIM-T2: Quant weekly trading rules + stop/take-profit

**Acceptance:** SIM-A2, SIM-A3, SIM-A4, SIM-A5; replaces ISO-week gate (TAS2/TAS3 semantics update).

**Files:**
- Create: `packages/ck-sim/src/ck_sim/trading_rules.py`
- Modify: `packages/ck-sim/src/ck_sim/engine.py`
- Modify: `packages/ck-sim/src/ck_sim/account.py`
- Modify: `config/sim/accounts/trend_main.yaml`
- Create: `packages/ck-sim/tests/test_trading_rules.py`
- Create: `packages/ck-sim/tests/test_stop_take_profit.py`
- Modify: `packages/ck-sim/tests/test_engine_rebalance.py`

- [ ] **Step 1: Write failing `trading_rules` tests**

```python
# packages/ck-sim/tests/test_trading_rules.py
from datetime import datetime
from ck_sim.account import SimAccount
from ck_sim.trading_rules import should_run_signal_trades

def test_weekly_tuesday_buy_allowed_sell_blocked():
    acct = SimAccount("trend_main", 100_000, 100_000)
    now = datetime(2026, 6, 16, 10, 0, 0)  # Tuesday
    can_buy, can_sell, _ = should_run_signal_trades(acct, now, "weekly")
    assert can_buy is True
    assert can_sell is False

def test_weekly_monday_both_allowed():
    acct = SimAccount("trend_main", 100_000, 100_000)
    now = datetime(2026, 6, 15, 10, 0, 0)  # Monday
    can_buy, can_sell, _ = should_run_signal_trades(acct, now, "weekly")
    assert can_buy is True
    assert can_sell is True

def test_weekly_monday_already_sold_today_blocks():
    acct = SimAccount("trend_main", 100_000, 100_000, last_signal_sell_date="2026-06-15")
    now = datetime(2026, 6, 15, 14, 0, 0)
    can_buy, can_sell, reason = should_run_signal_trades(acct, now, "weekly")
    assert can_buy is False
    assert can_sell is False
    assert "周一" in reason or "Monday" in reason or "已执行" in reason
```

- [ ] **Step 2: Implement `trading_rules.py`**

Port logic from `quant_engine/sim_trading/engine.py:should_run_signal_trades` using `last_signal_buy_date` / `last_signal_sell_date` on `SimAccount`.

- [ ] **Step 3: Extend `SimAccount`**

Add fields `last_signal_buy_date: str = ""`, `last_signal_sell_date: str = ""`.  
Load/save from `account.json`.  
On load: if missing but `last_rebalance_date` set, copy to both (migration per spec §3.3).

- [ ] **Step 4: Refactor `engine.run_once`**

1. Early exit if not `is_session_open()` — update MTM from quotes only, return 0.
2. Run stop-loss / take-profit loop first (uses `stop_loss_pct`, `take_profit_pct` from config; skip T+0 sells).
3. Call `should_run_signal_trades` for signal sell/buy sections.
4. Signal sells only when `can_sell`; signal buys only when `can_buy`.
5. Update `last_signal_buy_date` / `last_signal_sell_date` only when corresponding trades executed.
6. Remove `_should_rebalance` / ISO-week logic.

- [ ] **Step 5: Update `trend_main.yaml`**

```yaml
trading_rules: weekly_quant
stop_loss_pct: -8.0
take_profit_pct: 15.0
```

- [ ] **Step 6: Write stop/take-profit tests (SIM-A4/A5)**

```python
# packages/ck-sim/tests/test_stop_take_profit.py
# Fixture: held position with avg_cost 10, quote 9.1 → -9% triggers stop on Tuesday
```

- [ ] **Step 7: Update `test_engine_rebalance.py`**

Replace `test_run_once_skips_rebalance_on_same_week` with:
- Tuesday + `last_signal_buy_date=today` → no new buys
- Monday → signal sells run for positions below threshold

- [ ] **Step 8: Run tests**

```bash
uv run pytest packages/ck-sim/tests/test_trading_rules.py \
  packages/ck-sim/tests/test_stop_take_profit.py \
  packages/ck-sim/tests/test_engine_rebalance.py -v
```

Expected: SIM-A2–A5 pass.

---

### Task SIM-T3: `ck-sim session` CLI

**Acceptance:** SIM-A1, SIM-A9.

**Files:**
- Create: `packages/ck-sim/src/ck_sim/session.py`
- Modify: `packages/ck-sim/src/ck_sim/__main__.py`
- Create: `packages/ck-sim/tests/test_session.py`

- [ ] **Step 1: Write failing session test**

```python
# packages/ck-sim/tests/test_session.py
from unittest.mock import patch, call
from ck_sim.session import run_session_once

def test_run_session_once_calls_score_then_supervisor():
    with patch("ck_sim.session.run_score_batch_all") as score, \
         patch("ck_sim.session.run_supervisor") as sup:
        score.return_value = 0
        sup.return_value = 0
        assert run_session_once() == 0
        score.assert_called_once()
        sup.assert_called_once()
        assert score.call_args_list[0] < sup.call_args_list[0] or score.called_before(sup)
```

- [ ] **Step 2: Implement `session.py`**

```python
def run_session_once() -> int:
    from ck_sim.score_batch import run_score_batch
    from ck_sim.supervisor import list_accounts, run_supervisor
    for acct in list_accounts():
        run_score_batch(acct)
    return run_supervisor()

def run_session(*, once: bool = False, config_path: Path | None = None) -> int:
    # load interval_min from scoring.yaml
    # loop until session_should_exit() or once
    # skip score+supervisor when not is_session_open() and not first warmup iteration
```

- [ ] **Step 3: Register CLI**

```python
@main.command("session")
@click.option("--config", default=None, type=click.Path())
@click.option("--once", is_flag=True)
def session_cmd(config, once):
    raise SystemExit(run_session(once=once, config_path=...))
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest packages/ck-sim/tests/test_session.py -v
uv run ck-sim session --once  # manual smoke when warehouse mounted
```

Expected: tests pass; `--once` completes without error when data present.

---

### Task SIM-T4: Market session wrapper + plist

**Acceptance:** market feed starts at 09:14 pattern, exits by 15:05.

**Files:**
- Create: `scripts/market_session.sh`
- Modify: `deploy/launchd/com.ckplatform.market.plist`

- [ ] **Step 1: Create `market_session.sh`**

```bash
#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export CK_SSD_ROOT="${CK_SSD_ROOT:-/Volumes/OWC4T/ck-platform-data}"
export CK_LOCAL_ROOT="${CK_LOCAL_ROOT:-$ROOT/runtime}"
FEED_PID=""
cleanup() { [[ -n "$FEED_PID" ]] && kill "$FEED_PID" 2>/dev/null || true; }
trap cleanup EXIT INT TERM
"$ROOT/.venv/bin/ck-market" feed --config "$ROOT/config/market/feed.yaml" &
FEED_PID=$!
while true; do
  now_hm=$(date +%H:%M)
  [[ "$now_hm" > "15:05" || "$now_hm" == "15:05" ]] && break
  sleep 30
done
exit 0
```

- [ ] **Step 2: Update market plist `ProgramArguments`**

```xml
<string>cd ${CK_PLATFORM_ROOT} &amp;&amp; bash scripts/market_session.sh</string>
```

Add `CK_PLATFORM_ROOT` to `EnvironmentVariables`.

- [ ] **Step 3: Manual smoke**

```bash
bash scripts/market_session.sh &
sleep 5
pgrep -f "ck-market.*feed"
```

Expected: feed process running.

---

### Task SIM-T5: Sim launchd + install scripts

**Acceptance:** SIM-A5; `install_launchd.sh` loads four agents.

**Files:**
- Create: `deploy/launchd/com.ckplatform.sim.plist`
- Create: `scripts/install_launchd.sh`
- Create: `scripts/uninstall_launchd.sh`
- Modify: `docs/operations/scheduling.md`
- Modify: `docs/OPERATIONS.md`

- [ ] **Step 1: Create sim plist**

Mirror `com.ckplatform.market.plist`:
- Label: `com.ckplatform.sim`
- StartCalendarInterval: Hour 9, Minute 14 (two entries not needed — one start is enough; session loop handles rest)
- ProgramArguments: `cd ${CK_PLATFORM_ROOT} && .venv/bin/ck-sim session`
- Logs: `${CK_SSD_ROOT}/logs/sim/launchd.stdout.log`

- [ ] **Step 2: `install_launchd.sh`**

```bash
#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$HOME/Library/LaunchAgents"
SSD="${CK_SSD_ROOT:-/Volumes/OWC4T/ck-platform-data}"
mkdir -p "$SSD/logs/"{data,market,sim}
for f in ingest market valuation sim; do
  sed -e "s|\${CK_PLATFORM_ROOT}|$ROOT|g" -e "s|\${CK_SSD_ROOT}|$SSD|g" \
    "$ROOT/deploy/launchd/com.ckplatform.$f.plist" > "$DEST/com.ckplatform.$f.plist"
  launchctl unload "$DEST/com.ckplatform.$f.plist" 2>/dev/null || true
  launchctl load "$DEST/com.ckplatform.$f.plist"
done
echo "Loaded com.ckplatform.{ingest,market,valuation,sim}"
```

- [ ] **Step 3: `uninstall_launchd.sh`**

Unload + remove four plists from `~/Library/LaunchAgents/`.

- [ ] **Step 4: Update docs**

Add sim row to scheduling table; document `bash scripts/install_launchd.sh`.

- [ ] **Step 5: Manual verify (user machine)**

```bash
bash scripts/install_launchd.sh
launchctl list | grep ckplatform
```

Expected: four jobs listed.

---

### Task SIM-T6: Web convenience ensure (lifecycle decoupled)

**Acceptance:** SIM-A6, SIM-A7, SIM-A8.

**Files:**
- Create: `scripts/ensure_trading_services.sh`
- Modify: `scripts/serve_web.sh`
- Create: `tests/acceptance/test_ensure_trading_services.sh` (optional shell test)

- [ ] **Step 1: Create `ensure_trading_services.sh`**

```bash
#!/usr/bin/env bash
set -euo pipefail
# Skip weekends and outside 09:00-15:30
# If launchctl list shows com.ckplatform.sim loaded → kickstart
# Else nohup ck-sim session / market_session.sh with pgrep guard
```

Use `pgrep -f "ck_sim.*session"` and `pgrep -f "ck_market.*feed"` to avoid duplicates.

- [ ] **Step 2: Hook `serve_web.sh`**

```bash
if [[ "${SKIP_TRADING_SERVICES:-0}" != "1" ]]; then
  echo "==> ensure trading services (sim + market)"
  bash "$ROOT/scripts/ensure_trading_services.sh"
fi
```

- [ ] **Step 3: Document env vars**

In `serve_web.sh` header comment: `SKIP_TRADING_SERVICES=1`.

- [ ] **Step 4: Acceptance manual test (SIM-A6/A7)**

```bash
# Terminal 1
bash scripts/serve_web.sh
# Terminal 2 — verify sim+market PIDs exist
pgrep -fl "ck_sim.*session|ck_market.*feed"
# Kill uvicorn only
kill $(lsof -t -iTCP:8787 -sTCP:LISTEN)
# PIDs from terminal 2 should still exist
```

Expected: SIM-A7 — sim/market survive web kill.

---

### Task SIM-T7: CI gate + PROJECT memory

**Acceptance:** `bash scripts/ci.sh` green; spec status → Approved.

**Files:**
- Modify: `docs/superpowers/specs/2026-06-15-sim-automation-design.md` (Status: Approved)
- Modify: `docs/superpowers/memory/PROJECT.md`

- [ ] **Step 1: Full CI**

```bash
bash scripts/ci.sh
```

Expected: 347+ tests pass (new tests add ~15).

- [ ] **Step 2: Update PROJECT.md**

Add row: **S16** sim automation — Complete (or In progress until merged).

- [ ] **Step 3: Spec acceptance matrix**

| Spec ID | Task |
|---------|------|
| SIM-A1 | SIM-T3 |
| SIM-A2/A3 | SIM-T2 |
| SIM-A4/A5 | SIM-T2 |
| SIM-A5 (launchd) | SIM-T5 |
| SIM-A6/A7/A8 | SIM-T6 |
| SIM-A9 | SIM-T3 |

---

## Execution choice

After plan approval:

1. **Subagent-driven (recommended):** `ck-platform-subagent` skill — one task per worktree, TASK-LEDGER, ci gate per task.
2. **Inline:** implement SIM-T1 → T7 sequentially in current workspace.

---

## Notes

- **E1 parity:** stop/take-profit uses same `ck_contracts.execution` paths; no new execution math.
- **Import matrix:** ck-sim must not import ck-market; session helpers live in ck-contracts only.
- **Do not** add sim/market to `ck_web.app.lifespan`.
- Existing `test_engine_rebalance.py` ISO-week test **will break** — replace, do not dual-support ISO-week.
