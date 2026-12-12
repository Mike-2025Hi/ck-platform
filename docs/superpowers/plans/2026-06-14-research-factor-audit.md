# 回测层因子库与三层架构验收 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Port quant factor library into ck-research (approach A), wire Combo KB + grid/deep_dive, and enforce research→sim promotion via frozen ComboSnapshot — with catalog + parity tests proving sim/research stay decoupled.

**Architecture:** `ck-research/factors` is the sole formula source; `ck-contracts` owns `factor_formula_hash` and ComboSnapshot schema; grid writes `kb.parquet`; `ck-research promote export` writes `config/sim/accounts/*.yaml` + `promotions.json`; `ck-sim` keeps duplicate scoring in `score.py` with golden parity only (no import of ck-research).

**Tech Stack:** Python 3.11+, uv workspace, ck-contracts, ck-research, ck-sim, ck-validate, pandas, pytest, PyYAML.

**Spec:** `docs/superpowers/specs/2026-06-14-research-factor-audit-design.md` (F-CAT*, F-PAR*, S-S2*, KB-*, BT-*, PROMO-*, RB-F)

**Prerequisite:** `develop` at S13 complete (tier1 sim factors in `ck_sim/score.py`); quant-engine at `~/Projects/quant-engine` for golden generation only.

**Branch:** `feature/research-factor-audit` from `develop`

**Execution:** **Subagent-driven only** — per `ck-platform-subagent` skill: one task → implementer → spec review → code review → `ci.sh` → TASK-LEDGER. **No parallel implementers on same branch.** P4 E2E requires **user preflight approval** before any long run.

---

## File map

| File | Responsibility |
|------|----------------|
| `scripts/factor_catalog_check.py` | Scan quant vs ck; emit/check `tests/fixtures/factor_catalog.json` |
| `scripts/gen_factor_golden.py` | Offline quant golden vectors (subprocess, not runtime import) |
| `tests/fixtures/factor_catalog.json` | Committed catalog baseline |
| `tests/fixtures/golden_factors_a.parquet` | Phase A golden (tier1 四因子) |
| `tests/fixtures/tier1_ohlcv.parquet` | Reuse from ck-sim (shared OHLCV panel) |
| `tests/contract/test_factor_parity_a.py` | F-PAR-A: research vs sim vs golden |
| `tests/contract/test_combo_snapshot.py` | Static KB / account yaml validation (KB-4) |
| `packages/ck-contracts/src/ck_contracts/factors.py` | `factor_formula_hash`, `PHASE_A_FACTORS` |
| `packages/ck-research/src/ck_research/factors/trend.py` | Port tier1 + Phase B trend factors |
| `packages/ck-research/src/ck_research/factors/volume.py` | `vol_breakout_*`, `vol_price_trend`, `vol_ratio_*` |
| `packages/ck-research/src/ck_research/factors/volatility.py` | `atr_*`, `bb_position` |
| `packages/ck-research/src/ck_research/factors/base.py` | Expand `LANE_FACTOR_POOLS`, parity tiers |
| `packages/ck-research/src/ck_research/kb.py` | FactorKB port from quant |
| `packages/ck-research/src/ck_research/promote.py` | `export_combo_snapshot` CLI logic |
| `packages/ck-research/src/ck_research/scoring.py` | S2: raw mean + cross-section percentile (match sim) |
| `packages/ck-research/src/ck_research/worker.py` | fail-fast; `scoring_mode` dispatch |
| `tests/contract/test_scoring_s2.py` | S-S2-1 percentile parity research vs sim |
| `packages/ck-research/src/ck_research/runner.py` | KB update after grid; `pinned_combos` |
| `packages/ck-research/src/ck_research/run_meta.py` | manifest `factor_formula_hash` |
| `packages/ck-research/tests/test_factor_catalog.py` | F-CAT-2 unit hooks |
| `packages/ck-research/tests/test_kb.py` | KB-1, KB-2, KB-3 |
| `packages/ck-research/tests/test_combo_runnable.py` | BT-6 synthetic mini backtest |
| `packages/ck-research/tests/test_worker_failfast.py` | BT-2 |
| `packages/ck-research/tests/test_promote.py` | PROMO-1, PROMO-4, PROMO-5 |
| `packages/ck-sim/src/ck_sim/score_batch.py` | PROMO-6 formula_hash gate |
| `packages/ck-sim/tests/test_formula_hash_gate.py` | PROMO-6 |
| `config/research/lanes/trend/grid.yaml` | `pinned_combos` for tier1-aroon-oos |
| `config/sim/accounts/trend_main.yaml` | Add `factor_formula_hash`, `scoring_mode` |
| `tests/acceptance/test_research_promotion.py` | PROMO-2, PROMO-3 snapshot isolation |
| `tests/acceptance/test_research_workers.py` | BT-3 workers parity |
| `scripts/ci.sh` | Append catalog check + contract tests |

---

## Phase P0 — L1 catalog + tier1 port + parity + fail-fast

### Task RFA-T0: factor_formula_hash in ck-contracts

**Acceptance:** E1 extension — manifest can store factor hash.

**Files:**
- Create: `packages/ck-contracts/src/ck_contracts/factors.py`
- Create: `packages/ck-contracts/tests/test_factors.py`

- [ ] **Step 1: Write failing test**

```python
# packages/ck-contracts/tests/test_factors.py
from ck_contracts.factors import PHASE_A_FACTORS, factor_formula_hash

def test_phase_a_factors_list():
    assert set(PHASE_A_FACTORS) == {
        "adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"
    }

def test_factor_formula_hash_stable():
    h1 = factor_formula_hash(PHASE_A_FACTORS)
    h2 = factor_formula_hash(PHASE_A_FACTORS)
    assert h1 == h2
    assert len(h1) == 16
```

- [ ] **Step 2: Run — expect FAIL**

```bash
uv run pytest packages/ck-contracts/tests/test_factors.py -v
```

- [ ] **Step 3: Implement `factors.py`**

Hash = first 16 hex of SHA256(sorted factor names joined by `|`) — same canonical key as quant KB dedup.

- [ ] **Step 4: Re-run — expect PASS**

```bash
uv run pytest packages/ck-contracts/tests/test_factors.py -v
```

---

### Task RFA-T1: Port tier1 four factors to ck-research

**Acceptance:** F-CAT-2 partial; BT-6 prerequisite.

**Files:**
- Create: `packages/ck-research/src/ck_research/factors/volume.py`
- Modify: `packages/ck-research/src/ck_research/factors/trend.py` (add ADX, Aroon)
- Modify: `packages/ck-research/src/ck_research/factors/base.py` (`LANE_FACTOR_POOLS`, load_lane_factors)
- Modify: `packages/ck-research/src/ck_research/factors/__init__.py`
- Create: `packages/ck-research/tests/test_tier1_research_factors.py`

Port formulas from quant (reference only):

| Factor | quant source |
|--------|--------------|
| `adx_14` | `quant_engine/factor_hub/library/trend.py` |
| `aroon_oscillator` | same |
| `vol_breakout_20` | `quant_engine/factor_hub/library/volume.py` |
| `vol_price_trend` | same |

- [ ] **Step 1: Failing test — research registry contains Phase A**

```python
from ck_research.factors.base import get_factor, load_lane_factors, list_factors_for_lane

def test_trend_lane_has_phase_a_factors():
    load_lane_factors("trend")
    for name in ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"]:
        assert get_factor(name) is not None, name
    pool = list_factors_for_lane("trend")
    assert "adx_14" in pool
```

- [ ] **Step 2: Run — expect FAIL**

```bash
uv run pytest packages/ck-research/tests/test_tier1_research_factors.py -v
```

- [ ] **Step 3: Implement port** (match ck-sim `score.py` numerics on shared fixture)

- [ ] **Step 4: PASS**

```bash
uv run pytest packages/ck-research/tests/test_tier1_research_factors.py -v
```

---

### Task RFA-T2: Factor catalog script + baseline JSON

**Acceptance:** F-CAT-1, F-CAT-2.

**Files:**
- Create: `scripts/factor_catalog_check.py`
- Create: `tests/fixtures/factor_catalog.json` (generated then committed)
- Create: `packages/ck-research/tests/test_factor_catalog.py`

**Script behavior:**

1. Subprocess / parse quant registry via `QUANT_ENGINE_ROOT` python one-liner (expand_all → names + categories).
2. Load quant `availability.py` stub/market_wide sets (parse file or subprocess).
3. Introspect ck-research registry + ck-sim `_factor_series` branches (AST or explicit list in `ck_contracts.factors`).
4. Assign `parity_tier`: A = Phase A list; B = trend_seed extra 7 + small_cap runnable subset; else `none`.
5. Exit 1 if Phase A row missing `ck_research` or `ck_sim`.
6. `--update` writes JSON; CI compares to committed baseline.

- [ ] **Step 1: Write test**

```python
def test_factor_catalog_baseline_exists():
    path = Path("tests/fixtures/factor_catalog.json")
    assert path.exists()
    data = json.loads(path.read_text())
    phase_a = [r for r in data["factors"] if r.get("parity_tier") == "A"]
    assert len(phase_a) == 4
    assert all(r["ck_research"] and r["ck_sim"] for r in phase_a)
```

- [ ] **Step 2: Run catalog script with `--update` once quant path set**

```bash
QUANT_ENGINE_ROOT=~/Projects/quant-engine uv run python scripts/factor_catalog_check.py --update
uv run python scripts/factor_catalog_check.py
uv run pytest packages/ck-research/tests/test_factor_catalog.py -v
```

- [ ] **Step 3: Append to `scripts/ci.sh` before pytest**

```bash
echo "==> factor catalog"
uv run python scripts/factor_catalog_check.py
```

---

### Task RFA-T3: Golden parity F-PAR-A (research vs sim vs golden)

**Acceptance:** F-PAR-A; RB-F partial.

**Files:**
- Create: `scripts/gen_factor_golden.py`
- Create: `tests/fixtures/golden_factors_a.parquet`
- Create: `tests/contract/test_factor_parity_a.py`

- [ ] **Step 1: Generate golden (one-time, requires quant venv)**

```bash
QUANT_ENGINE_ROOT=~/Projects/quant-engine \
  uv run python scripts/gen_factor_golden.py --tier A \
  --fixture packages/ck-sim/tests/fixtures/tier1_ohlcv.parquet \
  --out tests/fixtures/golden_factors_a.parquet
```

- [ ] **Step 2: Write failing parity test**

```python
# tests/contract/test_factor_parity_a.py
# For each symbol in fixture, compare research Factor.compute vs ck_sim._factor_series vs golden
# rtol=1e-4, atol=1e-6
```

- [ ] **Step 3: Run — expect FAIL until research port matches sim**

```bash
uv run pytest tests/contract/test_factor_parity_a.py -v
```

- [ ] **Step 4: Fix research formulas until PASS**

---

### Task RFA-T4: compute_factors fail-fast (BT-2)

**Acceptance:** BT-2.

**Files:**
- Modify: `packages/ck-research/src/ck_research/worker.py`
- Create: `packages/ck-research/tests/test_worker_failfast.py`

- [ ] **Step 1: Failing test**

```python
def test_compute_factors_raises_on_unknown():
    worker = BacktestWorker()
    df = ...  # minimal panel
    with pytest.raises(ValueError, match="unknown factor"):
        worker.compute_factors(["not_a_factor"], df)
```

- [ ] **Step 2: Implement — raise ValueError listing missing names instead of silent continue**

- [ ] **Step 3: PASS**

```bash
uv run pytest packages/ck-research/tests/test_worker_failfast.py -v
```

---

### Task RFA-T5: Phase A combo synthetic backtest (BT-6)

**Acceptance:** BT-6.

**Files:**
- Create: `packages/ck-research/tests/test_combo_runnable.py`

- [ ] **Step 1: Test tier1 combo on synthetic 60-day 2-symbol panel**

```python
combo = {
    "combo_id": "tier1-aroon-oos",
    "strategy_id": "trend",
    "factors": ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"],
}
result = worker.evaluate(combo, "2024-01-01", "2024-02-28", price_data)
assert result.metrics.get("total_trades", 0) >= 1
```

- [ ] **Step 2: Run**

```bash
uv run pytest packages/ck-research/tests/test_combo_runnable.py -v
```

---

### Task RFA-T6: manifest factor_formula_hash

**Files:**
- Modify: `packages/ck-research/src/ck_research/run_meta.py`
- Modify: `tests/contract/test_execution_parity.py` (extend)

- [ ] **Step 1: Assert manifest includes hash for combo factors**

```bash
uv run pytest tests/contract/test_execution_parity.py -v
```

**P0 gate:** `bash scripts/ci.sh` green with catalog + F-PAR-A + BT-2 + BT-6.

---

## Phase P1 — Combo KB + grid + promote middle layer

### Task RFA-T7: FactorKB port

**Acceptance:** KB-1, KB-2, KB-3.

**Files:**
- Create: `packages/ck-research/src/ck_research/kb.py`
- Create: `packages/ck-research/tests/test_kb.py`

Port columns from quant `auto_research/kb.py`: `combo_id`, `strategy_id`, `factors`, `source`, `latest_sharpe`, `total_evaluations`, timestamps.

- [ ] **Step 1: Tests for add_combos dedup + import validation combos**

```python
def test_kb_dedup_by_strategy_and_factors_key():
    kb = FactorKB(tmp_path / "kb.parquet")
    c1 = {"combo_id": "a", "strategy_id": "trend", "factors": ["adx_14", "vol_breakout_20"]}
    c2 = {"combo_id": "b", "strategy_id": "trend", "factors": ["vol_breakout_20", "adx_14"]}
    assert kb.add_combos([c1]) == 1
    assert kb.add_combos([c2]) == 0
```

- [ ] **Step 2: Implement + import anchor/stack-aroon from JSON fixture**

```bash
uv run pytest packages/ck-research/tests/test_kb.py -v
```

---

### Task RFA-T8: Grid writes KB + pinned_combos

**Acceptance:** KB-1, BT-1.

**Files:**
- Modify: `packages/ck-research/src/ck_research/runner.py`
- Modify: `config/research/lanes/trend/grid.yaml`
- Create: `packages/ck-research/tests/test_runner_kb.py`

Add to `grid.yaml`:

```yaml
pinned_combos:
  - combo_id: tier1-aroon-oos
    factors: [adx_14, vol_breakout_20, vol_price_trend, aroon_oscillator]
    scoring_mode: percentile
```

`grid_seed_combos` merges pinned + combinatorial pool (exploratory combos default `scoring_mode: raw`); after grid, `kb.update_metrics(results)`.

- [ ] **Step 1: Unit test — pinned combo always in seed list**

```bash
uv run pytest packages/ck-research/tests/test_runner_kb.py -v
```

---

### Task RFA-T8b: S2 percentile scoring in research (S-S2-1, S-S2-3)

**Acceptance:** pinned combo evaluate 与 sim 截面 percentile 一致；manifest 标注 `scoring_mode`.

**Files:**
- Create: `packages/ck-research/src/ck_research/scoring.py`
- Modify: `packages/ck-research/src/ck_research/worker.py`
- Modify: `packages/ck-research/src/ck_research/run_meta.py`
- Create: `tests/contract/test_scoring_s2.py`

**Implement `scoring.py`:**

```python
def raw_composite(factor_values: pd.DataFrame) -> pd.Series:
    return factor_values.mean(axis=1)

def cross_section_percentile(scores: pd.Series) -> pd.Series:
    # match ck_sim.score.percentile_scores on a single date's cross-section
    ...

def composite_signal(factor_values: pd.DataFrame, *, mode: str) -> pd.Series:
    raw = raw_composite(factor_values)
    if mode == "percentile":
        # groupby date, apply percentile per cross-section
        ...
    return raw  # mode == "raw"
```

**Worker changes:**

- `evaluate(..., scoring_mode=combo.get("scoring_mode", "raw"))`
- pinned combos force `percentile`
- `build_run_manifest` includes `scoring_mode` per combo (S-S2-3)

- [ ] **Step 1: Failing test — same universe fixture, research percentile == sim**

```python
# tests/contract/test_scoring_s2.py
from ck_research.scoring import cross_section_percentile
from ck_sim.score import percentile_scores
# shared cross-section raw_composite vector → assert equal
```

- [ ] **Step 2: Integration — tier1 pinned combo uses percentile in evaluate**

```bash
uv run pytest tests/contract/test_scoring_s2.py packages/ck-research/tests/test_combo_runnable.py -v
```

**P1 gate:** KB tests + S-S2 + promote tests + BT-1 dry-run green.

---

### Task RFA-T9: promote export CLI

**Acceptance:** PROMO-1, PROMO-4, PROMO-5, S-S2-2; R-24 audit trail.

**Files:**
- Create: `packages/ck-research/src/ck_research/promote.py`
- Modify: `packages/ck-research/src/ck_research/__main__.py` (subcommand `promote export`)
- Create: `packages/ck-research/tests/test_promote.py`
- Modify: `config/sim/accounts/trend_main.yaml` (add hash fields)

CLI:

```bash
ck-research promote export \
  --lane trend --combo-id tier1-aroon-oos --run-id RUN \
  --account trend_main --audit-report /path/to/report.json \
  --dry-run
```

Writes yaml + calls `ck_sim.promotion.record_promotion` **via subprocess or duplicate JSON write** — must not add ck-research dep to ck-sim. Prefer: promote.py writes both files directly (duplicate small promotion writer) to keep sim free of research imports.

- [ ] **Step 1: Test audit FAIL blocks promote (mock report status)**

- [ ] **Step 2: Test exported yaml contains `factor_formula_hash`, frozen `universe`, `scoring_mode: percentile`**

- [ ] **Step 3: S-S2-2 — promote with `scoring_mode: raw` combo exit non-zero**

```bash
uv run pytest packages/ck-research/tests/test_promote.py -v
```

---

### Task RFA-T10: sim formula_hash gate (PROMO-6)

**Files:**
- Modify: `packages/ck-sim/src/ck_sim/score_batch.py`
- Create: `packages/ck-sim/tests/test_formula_hash_gate.py`

On `run_score_batch`, if account yaml has `factor_formula_hash` and computed hash of `factors` list mismatches → raise / log error and skip.

- [ ] **Step 1: Failing test with wrong hash in account yaml**

```bash
uv run pytest packages/ck-sim/tests/test_formula_hash_gate.py -v
```

---

### Task RFA-T11: Static combo snapshot validation (KB-4)

**Files:**
- Create: `tests/contract/test_combo_snapshot.py`

Cross-check every `config/sim/accounts/*.yaml` factors against catalog Phase A or KB fixture.

```bash
uv run pytest tests/contract/test_combo_snapshot.py -v
```

**P1 gate:** KB tests + promote tests + BT-1 dry-run green.

---

## Phase P2 — Phase B factors + deep_dive + workers

### Task RFA-T12: Port trend_seed Phase B factors

**Acceptance:** F-PAR-B.

**Files:**
- Extend: `packages/ck-research/src/ck_research/factors/volume.py`, `volatility.py`, `trend.py` (rsi)
- Create: `tests/contract/test_factor_parity_b.py`
- Update: `tests/fixtures/factor_catalog.json`

Factors: `vol_ratio_5`, `vol_ratio_20`, `vol_breakout_30`, `rsi_14`, `bb_position`, `atr_14` (vol_price_trend already in A).

- [ ] **Step 1: Golden + parity tests**

```bash
uv run pytest tests/contract/test_factor_parity_b.py -v
```

- [ ] **Step 2: Expand `LANE_FACTOR_POOLS.trend` only after F-PAR-B green**

---

### Task RFA-T13: deep_dive mode stub

**Acceptance:** BT-4.

**Files:**
- Create: `packages/ck-research/src/ck_research/deep_dive.py`
- Modify: `packages/ck-research/src/ck_research/__main__.py`
- Create: `packages/ck-research/tests/test_deep_dive.py`

Given `--base-combo-id tier1-aroon-oos --add-factor rsi_14`, seed one combo `source=deep_dive`, run single evaluate, append KB.

```bash
uv run pytest packages/ck-research/tests/test_deep_dive.py -v
```

---

### Task RFA-T14: Workers trades hash parity (BT-3)

**Acceptance:** RB1 extension.

**Files:**
- Create: `tests/acceptance/test_research_workers.py`

Same combo + data, `workers=1` vs `workers=2` → identical trades list hash.

```bash
uv run pytest tests/acceptance/test_research_workers.py -v
```

---

### Task RFA-T15: Universe param consistency (BT-5)

**Files:**
- Create: `tests/contract/test_universe_consistency.py`

Assert `config/research/lanes/trend/lane.yaml` universe block equals `config/sim/accounts/trend_main.yaml` universe block (after promote, yaml is frozen snapshot).

---

## Phase P3 — SSD acceptance

### Task RFA-T16: Warehouse mini backtest acceptance

**Acceptance:** optional RB-F full path.

**Files:**
- Create: `tests/acceptance/test_research_promotion.py`

Requires `CK_SSD_ROOT` mounted; run trend grid 10 symbols × 1 month; audit; promote dry-run; verify sim yaml unchanged when research grid.yaml edited.

```bash
CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data \
  uv run pytest tests/acceptance/test_research_promotion.py -v
```

---

## Phase P3+ — Factor matrix materialize MVP (R-08)

**Goal:** 避免 grid / 多次回测对同一因子重复计算；**不是**完全取代现算，而是 **读缓存优先、缺失再算** 的混合模式。

### 为什么需要（现况重复算了什么）

一次 `run_grid_baseline` 当前流程：

```text
_load_price_data()          ← warehouse 读盘 1 次（✓ 已共享）
for combo in combos:       ← 6 个 combo 默认
    compute_factors(...)  ← 每个 combo 对每个 symbol 重算因子公式
    composite + 回测引擎
```

**重复部分：**

| 重复项 | 次数（例：6 combo，pool 3 因子，800 股） | materialize 后 |
|--------|------------------------------------------|----------------|
| warehouse 读 OHLCV | 1 次 | 仍为 1 次（或 materialize 读 1 次写 cache） |
| 单因子公式（如 `adx_14`） | combo 含该因子就算一遍 → 最多 6×800 次 rolling | **1×800 次**，combo 只读列 |
| S2 percentile / 回测成交 | 每 combo 1 遍（**不应省**） | 不变 |
| ck-sim `score-batch` | 与 research **独立再算一遍** | 可选读 research cache（**不在 P3+ MVP**） |

结论：**你的理解对** — 同一 grid run 内，共享因子被重复计算；sim 层还有第三份重复。materialize 主要消除 **research grid 内的因子公式重复**，不消除 percentile/成交/sim 打分。

### 混合模式（非完全取代）

| 场景 | 行为 |
|------|------|
| lane 已 materialize，cache hit | `evaluate` 从 parquet **读因子列**，跳过 `Factor.compute` |
| 新因子 / cache miss / `--refresh-factors` | **回退现算**，并可选写回 cache |
| deep_dive 新增第 5 因子 | 只 **增量算新列**，merge 进矩阵 |
| 小窗口 smoke / 单测 | 默认 **不强制** materialize，现算即可 |
| sim score-batch | P3+ **仍现算**（隔离不变）；长期可读只读 cache 快照（单独 spec） |

**不是**「以后所有路径只读 matrix」—— matrix 存 **单因子 raw 值**，不存 combo 合成、percentile、成交结果。

### Task RFA-T17: materialize CLI + write path

**Acceptance:** R-08 cache key；写入 `${SSD}/backtest/lanes/{lane}/factors/` 或 `factor_cache_dir()` 约定路径。

**Files:**
- Create: `packages/ck-research/src/ck_research/materialize.py`
- Modify: `packages/ck-research/src/ck_research/__main__.py` (`materialize` subcommand)
- Modify: `packages/ck-research/src/ck_research/factor_cache.py` (manifest sidecar JSON)
- Create: `packages/ck-research/tests/test_materialize.py`

CLI:

```bash
ck-research materialize --lane trend \
  --factors adx_14,vol_breakout_20,vol_price_trend,aroon_oscillator \
  --start 2020-01-01 --end 2026-06-12
# optional: --refresh-factors  --warehouse-snapshot-id <from ingest manifest>
```

Output layout:

```text
${SSD}/backtest/lanes/trend/factors/
  manifest.json          # warehouse_snapshot_id, factor_formula_hash, factor list, written_at
  matrix.parquet         # long: date, symbol, factor, value  OR wide: date×symbol columns per factor
```

- [ ] **Step 1: Test materialize writes manifest + non-empty parquet for tier1 四因子 on synthetic warehouse stub**

- [ ] **Step 2: Test cache key changes when warehouse_snapshot_id or factor list changes**

```bash
uv run pytest packages/ck-research/tests/test_materialize.py -v
```

---

### Task RFA-T18: BacktestWorker read-through cache

**Acceptance:** grid 6 combo 时 `Factor.compute` 调用次数 = 因子数×股数，而非 combo 数倍。

**Files:**
- Modify: `packages/ck-research/src/ck_research/worker.py` (`compute_factors` → cache lookup first)
- Modify: `packages/ck-research/src/ck_research/runner.py` (optional preflight: warn if cache stale)
- Create: `packages/ck-research/tests/test_factor_cache_readthrough.py`

- [ ] **Step 1: With pre-built cache fixture, second combo evaluate must not call `Factor.compute` (mock/spy)**

- [ ] **Step 2: Missing factor column falls back to compute and logs once**

```bash
uv run pytest packages/ck-research/tests/test_factor_cache_readthrough.py -v
```

---

### Task RFA-T19: Grid integration + ops doc

**Files:**
- Modify: `docs/OPERATIONS.md` (when to run materialize before long grid)
- Modify: `config/research/lanes/trend/grid.yaml` optional `materialize_before_grid: true`

Recommended workflow:

```bash
ck-data ingest && ck-data status
ck-research materialize --lane trend --factors auto   # auto = lane pool Phase A∪B
ck-research run --lane trend --mode grid_baseline
```

- [ ] **Step 1: Document hybrid semantics（不取代现算；sim 仍独立）**

**P3+ gate:** materialize + read-through tests green；grid 6 combo 耗时较现算下降（`tests/performance/` 可选 baseline，R-26）。

---

## Phase P4 — Final E2E：trend 全组合 2025–2026 回测（用户门控）

**Goal:** 在 P0–P3+ 完成后，用 **真实 warehouse + 完整 trend 因子池 + 全部合法因子组合** 跑一遍端到端 grid；监控全程；失败则 fix 直至通过。**开跑前必须向用户汇报 preflight，用户书面确认后才执行。**

### 4.1 专用配置（与日常 grid 分离）

Create: `config/research/lanes/trend/e2e_final.yaml`

```yaml
# 仅 P4 最终验收使用 — 不替换 grid.yaml 日常默认值
mode: grid_baseline
window:
  start: "2025-01-01"
  end: "2026-06-12"          # 或 last closed trading day；preflight 打印实际 end
min_factors: 3
max_factors: 4               # 对齐 quant auto_research.trend_seed
max_combos: null             # 不截断 — 跑 pool 内全部 C(n,k)
factor_pool: auto            # = list_factors_for_lane("trend") 去 stub 后全集
pinned_combos:               # 额外必跑（S2 percentile）
  - combo_id: tier1-aroon-oos
    factors: [adx_14, vol_breakout_20, vol_price_trend, aroon_oscillator]
    scoring_mode: percentile
exploratory_scoring_mode: raw
require_materialize: true    # 必须先 RFA-T17 materialize
top_k: 8                     # 对齐 quant trend_seed / sim max_positions
# IS/OOS：grid 选优仅在 train；OOS 只验 top-N，避免同窗过拟合（E2E-FINAL-11）
selection_window:
  train_start: "2025-01-01"
  train_end: "2025-06-30"
  oos_start: "2025-07-01"
  oos_end: "2026-06-12"
pinned_eval:
  rebalance_freq: weekly     # tier1 pinned 对齐 sim；exploratory 仍可为 daily（见 §4.5）
```

**Universe（来自 `lane.yaml`，preflight 原样打印）：**

| 参数 | 值 |
|------|-----|
| mode | `liquidity_top` |
| top_n | 800 |
| min_avg_amount | 50,000,000（5000 万） |
| min_list_days | 60 |
| rolling_weekly | true |
| exclude_st | true |

### 4.2 组合数量估算（P2 完成后 trend pool）

设 trend lane 可运行因子 **n ≈ 11**（Phase A 四因子 + Phase B 七项 − 重复 `vol_price_trend`/`rsi_14` + 占位 `momentum_20`/`ma_trend_50` 等，以 preflight 实际列表为准）：

| min | max | 组合数公式 | n=11 时 |
|-----|-----|------------|---------|
| 3 | 4 | C(n,3)+C(n,4) | 165+330 = **495** |
| 2 | 2 | C(n,2) | 55（仅作对比；P4 默认 3–4） |

另加 **pinned** `tier1-aroon-oos` 1 条（percentile 模式，可能已在 495 内；若重复 KB 去重）。

**preflight 必须打印：** `n_factors`、`factor_names[]`、`combo_count`、`window`、`universe` 摘要、**预估 disk/耗时**、是否 cache hit。

### 4.3 用户门控流程（硬要求）

```text
1. subagent 完成 RFA-T20 Step 1 preflight（只规划，不跑 grid）
2. 向用户汇报：
   - 因子列表 + 数量 n
   - min/max factors → 总 combo 数
   - period: 2025-01-01 → end
   - 流动池: liquidity_top 800, rolling_weekly, ...
   - 是否已 materialize / warehouse 最新日期
3. 用户回复「确认开跑」或调整参数
4. 仅 then 执行 RFA-T20 Step 2 长跑 + E2E 监控
5. 失败 → fix → 从失败步骤重跑（不必重跑已通过 combo）→ 直至 E2E checklist 全绿
```

### 4.4 E2E 监控清单（E2E-FINAL-*）

| ID | 检查项 | 通过标准 |
|----|--------|----------|
| E2E-FINAL-1 | preflight | 用户已确认 combo 数 / period / universe |
| E2E-FINAL-2 | ingest | `ck-data status` 覆盖 window end；`lane.preflight_data()` OK |
| E2E-FINAL-3 | materialize | manifest `warehouse_snapshot_id` 与 run 一致 |
| E2E-FINAL-4 | grid 完成 | `progress.json` phase=done；completed == n_combos |
| E2E-FINAL-5 | 无静默失败 | 每个 combo metrics 非空；未知因子 0 容忍 |
| E2E-FINAL-6 | KB | kb.parquet 行数 ≥ combo 数（dedup 后）；strategy_id=trend |
| E2E-FINAL-7 | validate | `ck-validate audit --lane trend --run-id …` overall PASS |
| **E2E-FINAL-7b** | **合规硬门禁** | audit 中 **T1,T2,T3,S1,O6 必须 PASS**（`config/validate/defaults.yaml` fail_on）；不接受 WARN 顶替 |
| E2E-FINAL-8 | tier1 pinned | tier1-aroon-oos percentile run Sharpe/trades 有限值 |
| E2E-FINAL-9 | manifest | `execution_rules_hash` + `factor_formula_hash` 存在 |
| E2E-FINAL-10 | 产物 | `${SSD}/backtest/lanes/trend/runs/{run_id}/` results + trades 可读 |
| **E2E-FINAL-11** | **OOS 防过拟合** | grid **仅在 train 窗**（2025H1）选 top combo；对 top-N（默认 5）在 **oos 窗**（2025H2→）单 combo 重跑 evaluate；OOS metric 有限且 audit PASS |
| E2E-FINAL-12 | 执行语义记录 | preflight/verify 输出 **known deviations**（见 §4.5）；不阻塞 P4，但写入 run manifest |

### 4.5 交易合规与执行语义（P4 验收对照）

**research 回测已覆盖（L2 + ck-validate）：**

| 原则 | L2 `ck_contracts.execution` | L3 audit |
|------|------------------------------|----------|
| 涨停不买 / 跌停不卖 | ✅ `_limit_status` + `is_tradable` | T1 **fail_on** |
| 停牌不交易 | ✅ `suspended`（需 `trade_status` 入库） | T2 **fail_on** |
| T+1 当日买不可卖 | ✅ `buy_date == trade_date` | T3 |
| ST 排除 | ✅ `exclude_st` + `_is_st` | S1 **fail_on** |
| 佣金 / 滑点 / 100 股 | ✅ `execute_trade` | T4 |
| 多重检验 / grid 过拟合 | — | O6 **fail_on**（`n_combos`） |

**Known deviations（E2E-FINAL-12 写入 manifest，后续 wave 可修）：**

| 项 | 现状 | P4 期望 |
|----|------|---------|
| **成交时点** | T 日 close 信号 + 同日 close 成交 | 接受（日频 close-to-close）；manifest 标注 `execution_timing: close_same_day` |
| **调仓频率** | `grid.yaml` 有 `hold_days: 5` 但 **worker 未实现** → 实际 **每日** 调仓 | pinned tier1 验收跑 **weekly**（`pinned_eval.rebalance_freq`）；exploratory grid 可 daily 但不得与 tier1 promote 混淆 |
| **sim 涨跌停** | `ck_sim.engine` 硬编码 `limit_status="normal"` | P4 不阻塞；记入 E2E-FINAL-12；sim 合规修复单列 task |
| **未来函数自动扫描** | L2/L3 validate 为 deferred PASS | P4 不阻塞；tier1 因子靠 golden parity；universe 靠 rolling_weekly 设计 |
| **research vs sim** | scoring S2 对齐 percentile；执行路径仍不同 | tier1 pinned 必须 S2 + 同一 universe 参数 |

**Fix loop 优先级（E2E 失败时）：**

1. T1/T2/T3/S1 失败 → 查 `_limit_status` 入库 / worker 守卫  
2. O6 失败 → 预期（495 combo）；仅 **train 窗 top combo** 进入 E2E-FINAL-11 OOS，不以全 grid 最优 promote  
3. tier1 pinned 失败 → S2 percentile + weekly rebalance 路径  

### Task RFA-T20: Preflight CLI + user gate

**Files:**
- Create: `config/research/lanes/trend/e2e_final.yaml`
- Create: `scripts/trend_e2e_preflight.py`
- Modify: `packages/ck-research/src/ck_research/runner.py` (`--config e2e_final.yaml` 或 `--mode e2e_final`)

```bash
# Step 1 — 只汇报，不跑（subagent 输出给用户）
uv run python scripts/trend_e2e_preflight.py --lane trend

# 示例输出：
# Factors (11): adx_14, aroon_oscillator, ...
# Combos: 495 (min=3, max=4) + 1 pinned (tier1-aroon-oos, percentile)
# Period: train 2025-01-01→2025-06-30 (grid) + OOS 2025-07-01→2026-06-12 (top-N)
# Universe: liquidity_top top_n=800 rolling_weekly=true min_avg_amount=5e7
# Compliance: T1/T2/T3/S1/O6 required PASS after audit
# Known deviations: close_same_day; exploratory daily vs pinned weekly; sim limit_status TBD
# Warehouse last_date: ...
# Materialize cache: HIT/MISS at ...
# Estimated: ~N GB panel, ~H hours (workers=1)
# ACTION REQUIRED: reply to confirm before running
```

- [ ] **Step 1: Implement preflight; subagent posts summary to user; STOP**

- [ ] **Step 2: After user confirms — run E2E**

```bash
export CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data
ck-logd serve   # 文档要求长跑前
ck-research materialize --lane trend --factors auto --start 2025-01-01 --end 2026-06-12
ck-research run --lane trend --mode e2e_final --workers 1
ck-validate audit --lane trend --run-id <train_run_id>
# E2E-FINAL-11: evaluate top-N combos on OOS window only
uv run python scripts/trend_e2e_oos_eval.py --lane trend --train-run-id <id> --top-n 5
ck-validate audit --lane trend --run-id <oos_run_id>
```

- [ ] **Step 3: E2E monitor script or checklist doc**

Create: `scripts/trend_e2e_verify.py` — reads progress, KB, run manifest, audit summary.json; prints **E2E-FINAL-1..12** pass/fail (7b parses T1/T2/T3/S1/O6).

Create: `scripts/trend_e2e_oos_eval.py` — pick top-N from train run results, single-combo evaluate on OOS window.

- [ ] **Step 4: Fix loop** — any FAIL → subagent fixes → re-run failed stage → re-verify until all green.

**Acceptance:** E2E-FINAL-1..12 全绿（12 为 documented deviations 已写入 manifest）+ 用户已书面确认 preflight。

---

## Subagent execution map

| Phase | Tasks | Subagent batches |
|-------|-------|------------------|
| P0 | T0–T6 | 7 sequential implementer runs |
| P1 | T7–T11 | 6 runs（T8b 单独） |
| P2 | T12–T15 | 4 runs |
| P3 | T16 | 1 run（SSD） |
| P3+ | T17–T19 | 3 runs |
| **P4** | **T20** | **preflight → 等用户 → run → verify → fix loop** |

Worktree: `feature/research-factor-audit`（单分支顺序，禁止并行 implementer）。

Each subagent prompt: paste full task from this plan + spec § + run `bash scripts/ci.sh` before DONE (P4 Step 2 exempt ci during run, but verify script after).

---

## Verification checklist

| ID | Task | Command |
|----|------|---------|
| F-CAT-1/2 | RFA-T2 | `uv run python scripts/factor_catalog_check.py` |
| F-PAR-A | RFA-T3 | `uv run pytest tests/contract/test_factor_parity_a.py` |
| F-ISO-1 | existing | `uv run pytest tests/contract/test_import_isolation.py` |
| BT-2 | RFA-T4 | `uv run pytest packages/ck-research/tests/test_worker_failfast.py` |
| BT-6 | RFA-T5 | `uv run pytest packages/ck-research/tests/test_combo_runnable.py` |
| KB-* / S-S2 | RFA-T7–T8b | `test_kb.py`, `test_scoring_s2.py` |
| PROMO-* | RFA-T9–T11 | promote + formula_hash tests |
| F-PAR-B | RFA-T12 | `tests/contract/test_factor_parity_b.py` |
| BT-3/4/5 | RFA-T13–T15 | acceptance + contract |
| R-08 cache | RFA-T17–T19 | `test_materialize.py`, read-through |
| E2E-FINAL | RFA-T20 | preflight → **user OK** → full grid + verify |
| Full CI | P0–P1 | `bash scripts/ci.sh` |

---

## PROJECT.md update (after P0 complete)

Add row **S14** research factor audit — P0 complete when catalog + F-PAR-A + fail-fast in CI.

---

## 2.0 roadmap（post-P2, not in scope now）

When duplicate factor maintenance exceeds ~20 ports:

1. Add `packages/ck-contracts/factors/definitions/*.yaml` (DSL/AST)
2. `scripts/codegen_factors.py` → `ck-research/factors/_generated/` + `ck-sim/_generated_factors.py`
3. `factor_formula_hash` = hash(DSL content), not Python source
4. Optional: scoring pipeline in DSL for pinned combos

---

## Execution（已选定：Subagent-driven）

按 `ck-platform-subagent` 技能逐 task 执行 P0→P3+；**P4 最终 E2E 在 preflight 经用户确认后再跑**。

当前状态：**尚未开跑** — P0 第一个 subagent 任务（RFA-T0）待启动。P4 preflight 将在 P0–P3+ 完成后执行，届时汇报 combo 数 / period / 流动池供你决定。
