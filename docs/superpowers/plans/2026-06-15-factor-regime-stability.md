# Factor Regime Stability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship trend-lane factor regime stability analysis — pluggable `regimes.yaml`, `analyze regime-ic` CLI + JSON artifact, O2/O3/RS1/RS2 WARN checks in `ck-validate`, and Web Deep-dive regime IC panel — without blocking promote (A3 hard fail deferred).

**Architecture:** `ck-research/analyze/regime_ic.py` reuses `ic.py` daily IC + existing `regime.py` MA20 breadth; labels driven by `config/research/regimes.yaml` and `trend/lane.yaml`. `ck-validate` reads `analysis/regime_ic_{combo_id}.json` without importing `ck-research`. `ck-web` reads JSON via `research_readers` and triggers CLI via subprocess job runner (same as `analyze_ic`).

**Tech Stack:** Python 3.11+, uv workspace, pandas, click, ck-contracts, pytest, FastAPI + inline JS/ECharts.

**Spec:** `docs/superpowers/specs/2026-06-15-factor-regime-stability-design.md` (§4–§10)

**Branch:** `feature/factor-regime-stability` from `develop`; merge after `bash scripts/ci.sh`.

**Acceptance IDs:** RB-RS1, RB-RS2, RB-O2, RB-O3, RB-CLI, RB-WEB, RB-MAN

---

## File map

| File | Responsibility |
|------|----------------|
| `config/research/regimes.yaml` | Pluggable regime set catalog (v1: `ma20_breadth_v1`) |
| `config/research/lanes/trend/lane.yaml` | `regime_analysis.enabled` + `regime_set` |
| `config/validate/defaults.yaml` | Add RS1/RS2 to `warn_on`; A3 comment block |
| `config/validate/regime_stability.yaml` | Optional threshold overrides |
| `packages/ck-research/src/ck_research/analyze/ic.py` | Export `positive_ic_ratio`; shared helpers |
| `packages/ck-research/src/ck_research/analyze/regime_ic.py` | Regime labels, by_regime stats, rolling/yearly |
| `packages/ck-research/src/ck_research/regime_config.py` | Load/validate `regimes.yaml` + lane override |
| `packages/ck-research/src/ck_research/__main__.py` | `analyze regime-ic` CLI |
| `packages/ck-research/tests/test_regime_ic.py` | Unit + CLI contract tests |
| `packages/ck-validate/src/ck_validate/checks/oos.py` | Implement O2/O3 (replace stubs) |
| `packages/ck-validate/src/ck_validate/checks/regime.py` | RS1/RS2 checks |
| `packages/ck-validate/src/ck_validate/run_loader.py` | Load regime_ic JSON for best combo |
| `packages/ck-validate/src/ck_validate/runner.py` | Wire new checks; audit summary |
| `packages/ck-validate/tests/test_regime_checks.py` | RB-RS*, RB-O2, RB-O3 |
| `packages/ck-web/src/ck_web/research_readers.py` | `load_regime_ic_analysis` |
| `packages/ck-web/src/ck_web/routes/research.py` | GET regime-ic route |
| `packages/ck-web/src/ck_web/job_runner.py` | `analyze_regime_ic` job |
| `packages/ck-web/src/ck_web/templates/research.html` | Regime IC table + rolling chart |
| `packages/ck-web/tests/test_research_routes.py` | RB-WEB endpoint test |
| `packages/ck-web/tests/test_research_jobs.py` | Job type test |
| `docs/superpowers/memory/PROJECT.md` | Add S17 phase row |

---

## Phase FRS-1 — Config + IC helpers

### Task FRS-T1: Regime config catalog

**Files:**
- Create: `config/research/regimes.yaml`
- Create: `packages/ck-research/src/ck_research/regime_config.py`
- Create: `packages/ck-research/tests/test_regime_config.py`
- Modify: `config/research/lanes/trend/lane.yaml`

- [ ] **Step 1: Write failing tests** — load default set `ma20_breadth_v1`; unknown set raises; trend lane resolves `regime_set`

```bash
uv run pytest packages/ck-research/tests/test_regime_config.py -v
```

- [ ] **Step 2: Implement** `load_regime_catalog(config_root) -> dict`, `resolve_regime_set(lane_id, *, override=None) -> RegimeSetSpec`

- [ ] **Step 3: Append to `trend/lane.yaml`:**

```yaml
regime_analysis:
  enabled: true
  regime_set: ma20_breadth_v1
```

- [ ] **Step 4: Run tests — expect PASS**

---

### Task FRS-T2: `positive_ic_ratio` helper in ic.py

**Files:**
- Modify: `packages/ck-research/src/ck_research/analyze/ic.py`
- Modify: `packages/ck-research/tests/test_ic.py`

- [ ] **Step 1: Failing test** — `positive_ic_ratio(pd.Series([0.1, -0.1, 0.2])) == 2/3`

- [ ] **Step 2: Implement** `positive_ic_ratio(daily_ic: pd.Series) -> float`

- [ ] **Step 3: Optionally extend `summarize_ic`** to include `positive_ic_ratio` (backward compatible for existing IC JSON consumers)

```bash
uv run pytest packages/ck-research/tests/test_ic.py -v
```

---

## Phase FRS-2 — Regime IC analyzer + CLI

### Task FRS-T3: Label daily IC by MA20 breadth

**Files:**
- Create: `packages/ck-research/src/ck_research/analyze/regime_ic.py`
- Create: `packages/ck-research/tests/test_regime_ic.py`

**Acceptance:** RB-RS1 — synthetic daily_ic + breadth labels → `by_regime` buckets separate.

- [ ] **Step 1: Failing tests** for pure functions:
  - `label_daily_ic_by_regime(daily_ic, breadth_labels, regime_spec) -> dict[str, pd.Series]`
  - `summarize_regime_ic(labeled) -> dict` with `ic_mean`, `ic_ir`, `positive_ic_ratio`, `n_days`
  - Days with missing breadth excluded from all buckets

```bash
uv run pytest packages/ck-research/tests/test_regime_ic.py::test_label_daily_ic_by_regime -v
```

- [ ] **Step 2: Implement label + summarize** reusing `summarize_ic`, `positive_ic_ratio`, `compute_ma20_breadth_series` from `regime.py`

- [ ] **Step 3: Implement `compute_rolling_ic_windows(daily_ic, *, window_days=252, step_days=21)`** with rolling summary fields per spec §6

- [ ] **Step 4: Implement `compute_yearly_sharpe_from_trades(trades) -> dict[str, dict]`** using existing `metrics.py` if available; empty dict when no trades

---

### Task FRS-T4: End-to-end `analyze_regime_ic_from_panel` + CLI

**Files:**
- Modify: `packages/ck-research/src/ck_research/analyze/regime_ic.py`
- Modify: `packages/ck-research/src/ck_research/__main__.py`
- Modify: `packages/ck-research/tests/test_regime_ic.py`

**Acceptance:** RB-CLI

- [ ] **Step 1: Failing integration test** — reuse `test_ic.py` `_make_run_dir` fixture pattern; mock/patch price panel + factors OR use synthetic panel path; call `analyze_regime_ic(lane, run_id, combo_id)` → writes `analysis/regime_ic_c1.json` with required keys

```bash
uv run pytest packages/ck-research/tests/test_regime_ic.py::test_analyze_regime_ic_cli -v
```

- [ ] **Step 2: Implement** `analyze_regime_ic_from_panel(...)` and `analyze_regime_ic(lane_id, run_id, combo_id, *, regime_set=None)`

- [ ] **Step 3: Guard rails:**
  - `lane_id != "trend"` → exit code 2 + log message
  - `regime_analysis.enabled == false` → exit 3
  - Reuse `_resolve_price_panel`, `_load_combo_row` from `ic.py` (import or thin shared helper)

- [ ] **Step 4: CLI** under analyze group:

```bash
ck-research analyze regime-ic --lane trend --run-id RUN --combo-id COMBO [--regime-set ma20_breadth_v1]
```

- [ ] **Step 5: Run full test file — expect PASS**

```bash
uv run pytest packages/ck-research/tests/test_regime_ic.py -v
```

---

## Phase FRS-3 — ck-validate checks

### Task FRS-T5: Load regime_ic artifact in validate

**Files:**
- Modify: `packages/ck-validate/src/ck_validate/run_loader.py`
- Create: `packages/ck-validate/tests/fixtures/regime_ic_sample.json`

- [ ] **Step 1: Add** `RunContext.load_regime_ic(combo_id: str) -> dict | None` reading `{run_dir}/analysis/regime_ic_{combo_id}.json`

- [ ] **Step 2: Add helper** `RunContext.best_combo_id() -> str | None` — highest sharpe row in results (same logic as audit options)

- [ ] **Step 3: Unit test** loader reads fixture JSON

```bash
uv run pytest packages/ck-validate/tests/test_run_loader.py -v -k regime
```

---

### Task FRS-T6: Implement O2/O3 + RS1/RS2

**Files:**
- Modify: `packages/ck-validate/src/ck_validate/checks/oos.py`
- Create: `packages/ck-validate/src/ck_validate/checks/regime.py`
- Create: `packages/ck-validate/tests/test_regime_checks.py`
- Modify: `packages/ck-validate/src/ck_validate/runner.py`
- Modify: `config/validate/defaults.yaml`
- Create: `config/validate/regime_stability.yaml`

**Acceptance:** RB-O2, RB-O3, RB-RS1, RB-RS2

- [ ] **Step 1: Failing tests** with inline fixture dicts (no ck-research import):

| test | input | expected |
|------|-------|----------|
| `test_o2_warn_low_rolling` | `rolling.summary.median_positive_ic_ratio = 0.40` | O2 WARN |
| `test_o3_warn_negative_years` | yearly 2023/2024 both sharpe < 0 | O3 WARN |
| `test_rs1_warn_negative_regime` | `breadth_low.ic_mean = -0.02, n_days=100` | RS1 WARN |
| `test_rs2_warn_low_positive_ratio` | `overall.positive_ic_ratio = 0.40` | RS2 WARN |
| `test_missing_artifact_skip` | `None` payload | all SKIP |

```bash
uv run pytest packages/ck-validate/tests/test_regime_checks.py -v
```

- [ ] **Step 2: Implement checks:**

```python
check_o2_rolling_ic(report: dict | None, *, min_median_ratio=0.50) -> CheckResult
check_o3_yearly_sharpe(report: dict | None, *, max_negative_year_frac=0.50) -> CheckResult
check_rs1_regime_ic_mean(report: dict | None, *, min_days=60) -> CheckResult
check_rs2_overall_positive_ratio(report: dict | None, *, min_ratio=0.52) -> CheckResult
```

- [ ] **Step 3: Wire in `run_checks`** — load best combo regime_ic; pass to O2/O3/RS checks; replace stub O2/O3

- [ ] **Step 4: Update `defaults.yaml`:**

```yaml
warn_on: [O2, O3, O7, RS1, RS2]
# A3 TBD — When calibrated:
# fail_on: [T1, T2, L1, D1, S1, O6, RS1, O2]
```

- [ ] **Step 5: Extend audit HTML renderer** — regime stability section with by_regime ic_mean high vs low

- [ ] **Step 6: Run validate tests**

```bash
uv run pytest packages/ck-validate/tests/ -v -k "regime or o2 or o3"
```

---

## Phase FRS-4 — Web API + UI + jobs

### Task FRS-T7: Research reader + HTTP route

**Files:**
- Modify: `packages/ck-web/src/ck_web/research_readers.py`
- Modify: `packages/ck-web/src/ck_web/routes/research.py`
- Modify: `packages/ck-web/tests/test_research_routes.py`

**Acceptance:** RB-WEB

- [ ] **Step 1: Failing test** — fixture run dir with `analysis/regime_ic_c1.json` → GET `/api/research/lanes/trend/runs/{run}/combos/c1/regime-ic` returns 200 + `by_regime`

- [ ] **Step 2: Implement** `load_regime_ic_analysis(lane_id, run_id, combo_id)` mirroring `load_ic_analysis` (`_load_analysis_file(run_dir, "regime_ic", combo_id)`)

- [ ] **Step 3: Register route** `GET .../regime-ic` → 404 when missing

```bash
uv run pytest packages/ck-web/tests/test_research_routes.py -v -k regime
```

---

### Task FRS-T8: Job runner + panel button

**Files:**
- Modify: `packages/ck-web/src/ck_web/job_runner.py`
- Modify: `packages/ck-web/src/ck_web/routes/research.py`
- Modify: `packages/ck-web/tests/test_research_jobs.py`

- [ ] **Step 1: Failing test** — POST job `analyze_regime_ic` builds cmd `ck-research analyze regime-ic ...`

- [ ] **Step 2: Implement job type** in `build_research_cmd` / `run_research_job` (copy `analyze_ic` pattern)

- [ ] **Step 3: Allow job type** in POST validation list alongside `analyze_ic`

```bash
uv run pytest packages/ck-web/tests/test_research_jobs.py -v -k regime
```

---

### Task FRS-T9: Deep-dive UI — regime IC panel

**Files:**
- Modify: `packages/ck-web/src/ck_web/templates/research.html`

- [ ] **Step 1: Add UI block** below existing IC metrics:
  - Button **Run Regime IC** → `postPanelJob('analyze_regime_ic')`
  - Table: regime / ic_mean / ic_ir / positive_ic_ratio / n_days (+ overall row)
  - ECharts line: rolling windows `positive_ic_ratio` by `end_date`
  - Badge row for WARN hints (client-side threshold match spec defaults)

- [ ] **Step 2: Fetch** `regime-ic` endpoint when deep-dive panel opens (same pattern as IC load)

- [ ] **Step 3: Manual smoke** — open `/research`, select fixture/tier1 combo, verify table renders

---

## Phase FRS-5 — Docs, platform spec note, CI gate

### Task FRS-T10: PROJECT.md + spec cross-links

**Files:**
- Modify: `docs/superpowers/memory/PROJECT.md`
- Modify: `docs/superpowers/specs/2026-06-15-factor-regime-stability-design.md` (plan path in header)

- [ ] **Step 1: Add S17 row** — `Factor regime stability | In progress | feature/factor-regime-stability`

- [ ] **Step 2: Update spec header** `Plan: docs/superpowers/plans/2026-06-15-factor-regime-stability.md`

- [ ] **Step 3: Add platform spec changelog one-liner** in `2026-06-13-platform-decouple-design.md` §15.10 footnote: RS1/RS2 check IDs added 2026-06-15 (optional single-line; no full § rewrite)

---

### Task FRS-T11: Full CI + manual acceptance

**Acceptance:** RB-MAN

- [ ] **Step 1: Run full CI**

```bash
bash scripts/ci.sh
```

- [ ] **Step 2: Manual on SSD (if available)** — tier1-aroon-oos on e2e_final run:

```bash
ck-research analyze regime-ic --lane trend --run-id 2026-06-14T14_32_e2e_final --combo-id tier1-aroon-oos
ck-validate audit --lane trend --run-id 2026-06-14T14_32_e2e_final
```

- [ ] **Step 3: Record RB-MAN outcome** in `docs/superpowers/memory/TASK-LEDGER.md` — note breadth_high ic_mean vs breadth_low

---

## Optional (non-blocking)

### Task FRS-T12: LLM advise regime context

**Files:** `packages/ck-research/src/ck_research/llm/advise.py`

- [ ] If `regime_ic_{combo_id}.json` exists, inject `by_regime` summary into LLM context dict

Skip if time-boxed; spec §8.3 marks optional.

---

## Task dependency graph

```
FRS-T1 ─┬─► FRS-T3 ─► FRS-T4 ─┬─► FRS-T5 ─► FRS-T6
FRS-T2 ─┘                      ├─► FRS-T7 ─► FRS-T8 ─► FRS-T9
                               └─► FRS-T11 (manual)
FRS-T10 (anytime after FRS-T1)
FRS-T12 (optional)
```

**Suggested PR slices:**
1. FRS-T1 + T2 + T3 + T4 (ck-research only)
2. FRS-T5 + T6 (ck-validate + config)
3. FRS-T7 + T8 + T9 (ck-web)
4. FRS-T10 + T11 (docs + manual)

---

## Execution choice

After plan approval:

1. **Subagent-driven (recommended)** — invoke `ck-platform-subagent` skill; one task per worktree/subagent; TASK-LEDGER + `ci.sh` each slice.
2. **Inline in this session** — implement FRS-T1→T4 first, checkpoint, then validate/web.

Which execution mode do you want?
