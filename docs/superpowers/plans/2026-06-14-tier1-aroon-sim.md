# tier1-aroon-oos Sim 策略对齐 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Align `trend_main` with quant-engine production strategy `tier1-aroon-oos` — 4 factors, liquidity Top 800 universe, percentile scores 0–100, weekly rebalance with score gates — for both watch-market rankings and sim trading.

**Architecture:** `ck-sim` owns factor scoring, per-account universe resolution, `score-batch`, and `run` trading (no `ck-research` import). `ck-market` extends `tracked` feed to cover account universes. `ck-web` stays read-only. Factor formulas copied from quant-engine with parity tests.

**Tech Stack:** Python 3.11+, uv workspace, ck-contracts, ck-sim, ck-market, ck-web, pandas, pytest, FastAPI.

**Spec:** `docs/superpowers/specs/2026-06-14-tier1-aroon-sim-design.md` (§5–§7, acceptance TAS1–TAS6)

**Prerequisite:** `feature/watch-market` merged to `develop` (score-batch, rankings API, tracked feed, versions bus). If not merged, complete WM-T1–T8 first or implement on `feature/watch-market` branch.

**Branch:** `feature/tier1-aroon-sim` from `develop` (after watch-market merge)

---

## File map

| File | Responsibility |
|------|----------------|
| `packages/ck-sim/src/ck_sim/score.py` | 4 tier1 factors, `raw_score`, `percentile_scores` |
| `packages/ck-sim/src/ck_sim/universe.py` | `resolve_universe_symbols` (liquidity_top, copied from research) |
| `packages/ck-sim/src/ck_sim/score_batch.py` | per-account universe, global last_date, percentile, rankings |
| `packages/ck-sim/src/ck_sim/engine.py` | weekly rebalance, score thresholds, rankings-driven targets |
| `packages/ck-sim/src/ck_sim/account.py` | `last_rebalance_date` persistence |
| `packages/ck-sim/src/ck_sim/promotion.py` | extend `record_promotion` with `account_id`, `note` |
| `packages/ck-sim/tests/test_tier1_factors.py` | factor parity + percentile tests |
| `packages/ck-sim/tests/test_sim_universe.py` | liquidity_top universe tests |
| `packages/ck-sim/tests/test_score_batch.py` | extend: per-account universe, date fix, score 0–100 |
| `packages/ck-sim/tests/test_engine_rebalance.py` | weekly gate + buy/sell score thresholds |
| `packages/ck-sim/tests/fixtures/tier1_ohlcv.parquet` | shared OHLCV panel for factor parity |
| `config/sim/accounts/trend_main.yaml` | tier1-aroon-oos full config |
| `config/sim/scoring.yaml` | remove `universe: warehouse_full_a` if present |
| `packages/ck-market/src/ck_market/tracked.py` | union account universes + watchlist + positions |
| `packages/ck-market/tests/test_tracked.py` | tracked includes liquidity universe symbols |
| `packages/ck-web/src/ck_web/rankings.py` | pass through `raw_score` if present |
| `packages/ck-web/tests/test_rankings_routes.py` | score ∈ [0,100], combo_id in meta |
| `scripts/record_tier1_promotion.py` | bootstrap `runtime/audit/promotions.json` |
| `docs/OPERATIONS.md` | tier1 startup notes |
| `docs/superpowers/memory/PROJECT.md` | S13 status |

---

### Task TAS-T0: Prerequisite — watch-market on develop

**Acceptance:** `score-batch`, `rankings.json`, `tracked` feed, `versions.json` bus exist on target branch.

- [ ] **Step 1:** Merge `feature/watch-market` → `develop` (or confirm already merged)

```bash
git checkout develop
git merge feature/watch-market
bash scripts/ci.sh
```

- [ ] **Step 2:** Verify artifacts

```bash
test -f packages/ck-sim/src/ck_sim/score_batch.py
test -f packages/ck-market/src/ck_market/tracked.py
uv run pytest packages/ck-sim/tests/test_score_batch.py -v
```

Expected: score_batch module exists; tests pass.

---

### Task TAS-T1: Four tier1 factors + percentile scoring

**Files:**
- Modify: `packages/ck-sim/src/ck_sim/score.py`
- Create: `packages/ck-sim/tests/test_tier1_factors.py`
- Create: `packages/ck-sim/tests/fixtures/tier1_ohlcv.parquet` (small 30-row panel, 2 symbols)

**Acceptance:** TAS1 partial — factor parity; scores bounded after percentile.

- [ ] **Step 1: Write failing tests**

```python
# packages/ck-sim/tests/test_tier1_factors.py
import numpy as np
import pandas as pd
import pytest
from pathlib import Path

from ck_sim.score import _factor_series, build_scores, percentile_scores

FIXTURE = Path(__file__).parent / "fixtures" / "tier1_ohlcv.parquet"
FACTORS = ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"]


def _panel():
    return pd.read_parquet(FIXTURE)


def test_tier1_factors_produce_finite_values():
    panel = _panel()
    for sym, sub in panel.groupby("symbol"):
        sub = sub.sort_values("date").reset_index(drop=True)
        for name in FACTORS:
            s = _factor_series(sub, name)
            assert s.notna().sum() > 0, name
            assert np.isfinite(s.dropna()).all(), name


def test_percentile_scores_range_0_100():
    raw = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    out = percentile_scores(raw)
    assert out.min() >= 0
    assert out.max() <= 100
    assert out.idxmax() == raw.idxmax()


def test_build_scores_emits_raw_score(monkeypatch, tmp_path):
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    panel = _panel()
    symbols = sorted(panel["symbol"].unique())
    # monkeypatch WarehouseReader via conftest or inline stub — see Step 3
    ...
```

- [ ] **Step 2: Run test — expect FAIL**

```bash
uv run pytest packages/ck-sim/tests/test_tier1_factors.py -v
```

Expected: `adx_14` unknown factor or `percentile_scores` not found.

- [ ] **Step 3: Implement in `score.py`**

Port from quant-engine (reference only, no import):

| Factor | Source file |
|--------|-------------|
| `adx_14` | `quant_engine/factor_hub/library/trend.py` `ADX(window=14)` |
| `aroon_oscillator` | same `AroonOscillator` |
| `vol_breakout_20` | `quant_engine/factor_hub/library/volume.py` `VolumeBreakout(20)` |
| `vol_price_trend` | same `VolPriceTrend` |

Add:

```python
def percentile_scores(raw: pd.Series) -> pd.Series:
    valid = raw.notna()
    out = pd.Series(index=raw.index, dtype=float)
    if not valid.any():
        return out
    ranks = raw[valid].rank(pct=True, method="average")
    out.loc[valid] = (ranks * 100).clip(0, 100)
    return out
```

Update `build_scores` to write `raw_score` (composite mean) alongside `score` (= raw until batch applies percentile).

Keep legacy factors (`momentum_20`, etc.) for other accounts.

- [ ] **Step 4: Build fixture**

Generate `tier1_ohlcv.parquet` with 2 symbols × 30 days synthetic OHLCV; store last-row factor values in test as regression anchors (compute once via quant script, hardcode in test).

- [ ] **Step 5: Run tests**

```bash
uv run pytest packages/ck-sim/tests/test_tier1_factors.py -v
```

Expected: PASS

---

### Task TAS-T2: Per-account universe (`ck_sim/universe.py`)

**Files:**
- Create: `packages/ck-sim/src/ck_sim/universe.py`
- Create: `packages/ck-sim/tests/test_sim_universe.py`

**Acceptance:** TAS1 partial — `resolve_universe_symbols` returns Top N by liquidity.

- [ ] **Step 1: Write failing tests**

```python
# packages/ck-sim/tests/test_sim_universe.py
import pandas as pd
from ck_sim.universe import liquidity_top_from_panel, resolve_universe_symbols


def test_liquidity_top_from_panel_top_n():
    rows = []
    for sym, amt in [("AAA.SH", 1e9), ("BBB.SH", 1e8), ("CCC.SH", 1e7)]:
        for d in range(60):
            rows.append({"symbol": sym, "date": f"2024-01-{d+1:02d}", "close": 10.0,
                         "volume": 1e6, "amount": amt, "high": 10.5, "low": 9.5})
    panel = pd.DataFrame(rows)
    cfg = {"mode": "liquidity_top", "top_n": 2, "min_avg_amount": 0, "min_list_days": 30}
    chosen = liquidity_top_from_panel(panel, "2024-02-28", cfg)
    assert chosen == ["AAA.SH", "BBB.SH"]


def test_resolve_universe_symbols_mode_symbols():
    cfg = {"universe": {"mode": "symbols", "symbols": ["600519.SH"]}}
    assert resolve_universe_symbols(cfg, as_of="2026-06-14") == ["600519.SH"]
```

- [ ] **Step 2: Run test — expect FAIL**

```bash
uv run pytest packages/ck-sim/tests/test_sim_universe.py -v
```

- [ ] **Step 3: Implement**

Copy `liquidity_top_from_panel`, `_is_index_symbol` from `packages/ck-research/src/ck_research/rolling_universe.py` (lines 17–86). Add:

```python
def resolve_universe_symbols(account_config: dict, *, as_of: str) -> list[str]:
    uni = account_config.get("universe") or {}
    mode = uni.get("mode", "symbols")
    if mode == "symbols":
        return list(uni.get("symbols") or account_config.get("symbols") or [])
    if mode == "liquidity_top":
        reader = WarehouseReader()
        panel = reader.load_daily_extended([], ...)  # load broad panel — see research pattern
        return liquidity_top_from_panel(panel, as_of, uni)
    raise ValueError(f"unknown universe mode: {mode}")
```

For `liquidity_top`, load warehouse panel via `WarehouseReader` using same approach as `ck_research/universe.py` `liquidity_top_n` (read recent parquet, filter). **Do not** import `ck_research`.

- [ ] **Step 4: Run tests**

```bash
uv run pytest packages/ck-sim/tests/test_sim_universe.py -v
```

Expected: PASS

---

### Task TAS-T3: `score_batch` per-account universe + date fix + percentile

**Files:**
- Modify: `packages/ck-sim/src/ck_sim/score_batch.py`
- Modify: `packages/ck-sim/tests/test_score_batch.py`

**Acceptance:** TAS1 — rankings ≤800; all `score` ∈ [0,100]; single `last_date`; `meta.combo_id=tier1-aroon-oos`.

- [ ] **Step 1: Write failing tests**

```python
def test_score_batch_uses_account_universe_and_percentile(tmp_path, monkeypatch):
    # Setup trend_main.yaml with liquidity_top top_n=5, tier1 factors
    # Stub warehouse panel with 10 symbols
    run_score_batch("trend_main", top_n=5)
    rankings = json.loads((runtime / "scores/trend_main/rankings.json").read_text())
    assert rankings["combo_id"] == "tier1-aroon-oos"
    assert len(rankings["items"]) <= 5
    scores = [i["score"] for i in rankings["items"]]
    assert all(0 <= s <= 100 for s in scores)
    latest = pd.read_parquet(runtime / "scores/trend_main/latest.parquet")
    assert latest["date"].nunique() == 1  # no mixed dates
```

- [ ] **Step 2: Run test — expect FAIL**

```bash
uv run pytest packages/ck-sim/tests/test_score_batch.py::test_score_batch_uses_account_universe_and_percentile -v
```

- [ ] **Step 3: Implement `score_batch.py` changes**

1. Replace `load_warehouse_symbols()` with `resolve_universe_symbols(engine.config, as_of=end)`
2. Remove per-chunk `_latest_rows`; concat all chunks → filter `date == global_max_date`
3. Apply `percentile_scores` on `raw_score` column for that date截面
4. `build_rankings_payload`: include `combo_id`, `raw_score` per item
5. `meta.json`: add `combo_id`, `factors`, `universe_mode`

- [ ] **Step 4: Run full score_batch tests**

```bash
uv run pytest packages/ck-sim/tests/test_score_batch.py -v
```

Expected: PASS

---

### Task TAS-T4: Account config + promotion record

**Files:**
- Modify: `config/sim/accounts/trend_main.yaml`
- Modify: `config/sim/scoring.yaml` (drop global `universe: warehouse_full_a` if present)
- Create: `scripts/record_tier1_promotion.py`
- Modify: `packages/ck-sim/src/ck_sim/promotion.py` (optional `account_id`, `note` fields)

**Acceptance:** TAS6 — `promotions.json` contains tier1-aroon-oos entry.

- [ ] **Step 1: Update `trend_main.yaml`** per spec §4.1 (remove `symbols` list)

- [ ] **Step 2: Write failing test**

```python
# packages/ck-sim/tests/test_promotion.py
from ck_sim.promotion import load_promotions, record_promotion

def test_record_promotion_includes_account_id(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    record_promotion(
        combo_id="tier1-aroon-oos",
        lane_id="trend",
        run_id="quant-engine-oos",
        audit_report_path="quant-engine/.../candidates_validation.json",
        account_id="trend_main",
        note="OOS Sharpe 0.728",
    )
    data = load_promotions()
    assert data["promotions"][-1]["account_id"] == "trend_main"
```

- [ ] **Step 3: Implement promotion extension + script**

```bash
uv run python scripts/record_tier1_promotion.py
```

- [ ] **Step 4: Run test**

```bash
uv run pytest packages/ck-sim/tests/test_promotion.py -v
```

Expected: PASS

---

### Task TAS-T5: Sim engine — weekly rebalance + score gates

**Files:**
- Modify: `packages/ck-sim/src/ck_sim/engine.py`
- Modify: `packages/ck-sim/src/ck_sim/account.py`
- Create: `packages/ck-sim/tests/test_engine_rebalance.py`

**Acceptance:** TAS2, TAS3 — rebalance day trades with score≥80; non-rebalance day no trades.

- [ ] **Step 1: Write failing tests**

```python
def test_run_once_skips_rebalance_on_same_week(tmp_path, monkeypatch):
    # account.last_rebalance_date = this Monday; today = Wednesday
    # rankings with sell/buy signals present
    engine.run_once()
    # assert no new trades recorded

def test_run_once_buys_only_above_buy_score_min(tmp_path, monkeypatch):
    # rankings: sym A score=85, sym B score=70; rebalance day
    engine.run_once()
    assert "A" in positions
    assert "B" not in positions
```

- [ ] **Step 2: Run test — expect FAIL**

```bash
uv run pytest packages/ck-sim/tests/test_engine_rebalance.py -v
```

- [ ] **Step 3: Implement engine changes**

1. `SimAccount`: add `last_rebalance_date: str = ""` to dataclass + save/load
2. `_is_rebalance_day(config, today) -> bool`: `rebalance_freq: weekly` → True if ISO week changed vs `last_rebalance_date`
3. `_load_rankings(account_id) -> pd.DataFrame` from `scores/{id}/rankings.json` or `latest.parquet`
4. On rebalance day:
   - Sell: held symbols with `score <= sell_score_max` OR not in top `max_positions`
   - Buy: unheld symbols with `score >= buy_score_min`, up to `max_buys_per_cycle`, budget = `cash * position_ratio` per slot (align quant)
5. On non-rebalance day: skip sell/buy loops; still `acct.save()`
6. Remove dependency on yaml `symbols`

- [ ] **Step 4: Run tests + SA1 unchanged**

```bash
uv run pytest packages/ck-sim/tests/test_engine_rebalance.py packages/ck-sim/tests/test_sim_contract.py -v
```

Expected: PASS (E1 execution rules unchanged)

---

### Task TAS-T6: Tracked feed — account universe union

**Files:**
- Modify: `packages/ck-market/src/ck_market/tracked.py`
- Modify: `packages/ck-market/tests/test_tracked.py`

**Acceptance:** TAS5 — tracked set includes liquidity universe symbols.

- [ ] **Step 1: Write failing test**

```python
def test_tracked_includes_account_universe_symbols(tmp_path, monkeypatch):
    # trend_main.yaml with universe top_n=3 stub
    # assert load_tracked_symbols() contains those symbols
```

- [ ] **Step 2: Implement**

In `load_tracked_symbols()`:

```python
from ck_sim.supervisor import list_accounts
from ck_sim.engine import SimEngine
from ck_sim.universe import resolve_universe_symbols

for account_id in list_accounts():
    cfg = SimEngine.from_account(account_id).config
    if cfg.get("universe"):
        symbols |= set(resolve_universe_symbols(cfg, as_of=today))
```

**Import note:** `ck-market` → `ck-sim` is allowed (not in FORBIDDEN matrix). Verify `scripts/check_imports.py` — if blocked, duplicate a thin `load_account_universe_symbols()` in `ck-market` that reads yaml only (no scoring import).

- [ ] **Step 3: Run tests**

```bash
uv run pytest packages/ck-market/tests/test_tracked.py -v
bash scripts/check_imports.py
```

Expected: PASS; import isolation OK

---

### Task TAS-T7: Web rankings — score 0–100 display

**Files:**
- Modify: `packages/ck-web/src/ck_web/rankings.py` (if needed)
- Modify: `packages/ck-web/tests/test_rankings_routes.py`

**Acceptance:** TAS4 — API returns percentile scores; meta shows `combo_id`.

- [ ] **Step 1: Update test fixtures** — rankings.json with scores 0–100, `combo_id`

- [ ] **Step 2: Run test**

```bash
uv run pytest packages/ck-web/tests/test_rankings_routes.py -v
```

- [ ] **Step 3: Minimal code change** — ensure `load_rankings` passes `combo_id` from JSON; `trade.html` already shows `score.toFixed(4)` — change to `toFixed(1)` for 0–100 display

---

### Task TAS-T8: Docs, ops, CI gate

**Files:**
- Modify: `docs/OPERATIONS.md`
- Modify: `docs/superpowers/memory/PROJECT.md`
- Modify: `docs/superpowers/specs/2026-06-14-watch-market-design.md` §3.4 footnote (universe per account)

**Acceptance:** TAS1–TAS6 manual smoke; CI green.

- [ ] **Step 1: Update OPERATIONS.md**

```markdown
## tier1-aroon-oos sim
- Factors: adx_14, vol_breakout_20, vol_price_trend, aroon_oscillator
- Universe: liquidity_top 800 per account
- score-batch → sim run (weekly rebalance)
```

- [ ] **Step 2: PROJECT.md** — add S13 row: tier1-aroon sim alignment

- [ ] **Step 3: Full CI**

```bash
bash scripts/ci.sh
```

Expected: all tests pass

- [ ] **Step 4: Manual smoke (requires CK_SSD_ROOT)**

```bash
export CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data
export CK_LOCAL_ROOT=./runtime
uv run python -m ck_sim score-batch --account trend_main
uv run python -m ck_sim run --account trend_main
bash scripts/serve_trade.sh  # verify /trade Top 800 scores 0–100
```

---

## Spec requirement traceability

| Spec § | Task |
|--------|------|
| §5.1 universe.py | TAS-T2 |
| §5.2 score.py factors + percentile | TAS-T1 |
| §5.3 score_batch | TAS-T3 |
| §5.4 engine | TAS-T5 |
| §5.5 tracked | TAS-T6 |
| §5.6 promotions | TAS-T4 |
| §6 rankings shape | TAS-T3, TAS-T7 |
| §7 TAS1 | TAS-T3, TAS-T8 |
| §7 TAS2–TAS3 | TAS-T5 |
| §7 TAS4 | TAS-T7 |
| §7 TAS5 | TAS-T6 |
| §7 TAS6 | TAS-T4 |

---

## Execution options

**1. Subagent-driven (recommended)** — one task per subagent, spec review + `ci.sh` between tasks; use `ck-platform-subagent` skill.

**2. Inline sequential** — same session, task-by-task with checkpoints.

**3. Parallel after TAS-T1** — TAS-T2 (universe) and TAS-T4 (config) can run in parallel once TAS-T0 done; TAS-T3 depends on TAS-T1+T2; TAS-T5 depends on TAS-T3; TAS-T6 depends on TAS-T2.

Which approach do you want to use?
