# Research Web UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace thin `/research` pages with a master-detail Research UI: combo tables (IS/OOS metrics, sort, multi-select compare drawer), Deep-dive panel (stats + DeepSeek advise + batch deep_dive), and weight optimize — without `ck-web` importing `ck-research`.

**Architecture:** `ck-research` owns metrics enrichment, IC, weight optimize, LLM advise, and deep_dive batch CLIs. `ck-web` reads SSD `backtest/lanes/*/runs/*` parquet/json via `ck_contracts.paths.StoragePaths` only; long jobs triggered via subprocess (same pattern as `POST .../audit`). UI reuses `/trade` CSS/ECharts patterns.

**Tech Stack:** FastAPI, inline HTML+JS, ECharts 5, pandas (parquet in web readers only), uv workspace, pytest.

**Spec:** `docs/superpowers/specs/2026-06-14-research-web-ui-design.md` (§3–§8)

**Branch:** `feature/s15-research-web-ui` from `develop`; merge after `bash scripts/ci.sh`.

---

## File map

| File | Responsibility |
|------|----------------|
| `packages/ck-research/src/ck_research/metrics.py` | Sharpe, ann_return, max_dd from equity/trades |
| `packages/ck-research/src/ck_research/enrich.py` | `enrich_run` — patch `results.parquet` IS/OOS columns |
| `packages/ck-research/src/ck_research/analyze/ic.py` | Lightweight IC + quintile spread |
| `packages/ck-research/src/ck_research/analyze/marginal.py` | Leave-one-out delta Sharpe |
| `packages/ck-research/src/ck_research/optimize/weights.py` | Simplex grid on IS Sharpe |
| `packages/ck-research/src/ck_research/scoring.py` | Add `weighted_composite` |
| `packages/ck-research/src/ck_research/llm/deepseek.py` | Port DeepSeek advise from quant-engine |
| `packages/ck-research/src/ck_research/jobs.py` | Write/read `runtime/research/jobs/{id}.json` |
| `packages/ck-research/src/ck_research/__main__.py` | CLI: enrich, analyze ic, llm advise, optimize, deep-dive batch |
| `packages/ck-web/src/ck_web/research_readers.py` | SSD run/combo/equity read helpers |
| `packages/ck-web/src/ck_web/routes/research.py` | Research + job HTTP API |
| `packages/ck-web/src/ck_web/templates/research.html` | Master-detail UI (replace stub) |
| `packages/ck-web/tests/test_research_routes.py` | API tests with fixture run dir |
| `config/research/llm.yaml` | LLM provider config |
| `config/env/.env.example` | Document `DEEPSEEK_API_KEY` |

---

## Phase RUI-1 — Metrics + enrich + combo APIs + UI shell

### Task RUI-T1: Portfolio metrics module

**Files:**
- Create: `packages/ck-research/src/ck_research/metrics.py`
- Create: `packages/ck-research/tests/test_metrics.py`

- [ ] **Step 1: Write failing tests** — known daily equity series → sharpe, ann_return, max_dd within tolerance

```bash
uv run pytest packages/ck-research/tests/test_metrics.py -v
```

- [ ] **Step 2: Implement** `equity_curve_from_trades(trades, initial_capital, price_panel)` and `summarize_metrics(equity_series) -> dict`

- [ ] **Step 3: Run tests — expect PASS**

---

### Task RUI-T2: Worker emits base metrics on evaluate

**Files:**
- Modify: `packages/ck-research/src/ck_research/worker.py`
- Modify: `packages/ck-research/tests/test_worker.py`

- [ ] **Step 1: Extend `EvalResult.metrics`** with `sharpe`, `ann_return`, `max_dd` (keep `total_return`, `total_trades` for compat)

- [ ] **Step 2: Run** `uv run pytest packages/ck-research/tests/test_worker.py -v`

---

### Task RUI-T3: enrich_run CLI (full + IS/OOS windows)

**Files:**
- Create: `packages/ck-research/src/ck_research/enrich.py`
- Create: `packages/ck-research/tests/test_enrich.py`
- Modify: `packages/ck-research/src/ck_research/__main__.py`

**Acceptance:** Spec §3.3 — atomic replace `results.parquet`; read `selection_window` from lane grid yaml when manifest lacks IS/OOS bounds.

- [ ] **Step 1: Failing test** — fixture run with `details/*.json.gz` → enrich adds `is_sharpe`, `oos_sharpe` columns

```bash
uv run pytest packages/ck-research/tests/test_enrich.py -v
```

- [ ] **Step 2: Implement** `enrich_run(lane_id, run_id)` — load trades per combo, slice by IS/OOS dates, write tmp parquet + rename

- [ ] **Step 3: CLI** `ck-research enrich-run --lane trend --run-id <id>`

- [ ] **Step 4: Run tests — expect PASS**

---

### Task RUI-T4: ck-web research readers

**Files:**
- Create: `packages/ck-web/src/ck_web/research_readers.py`
- Create: `packages/ck-web/tests/fixtures/research_run/` (mini manifest + results.parquet + one detail gzip)

- [ ] **Step 1: Implement** (no ck_research import):
  - `list_runs(lane_id) -> list[dict]`
  - `load_run_detail(lane_id, run_id) -> dict` — merge manifest + selection_window from config path
  - `load_combos(lane_id, run_id, *, sort, order, offset, limit) -> dict`
  - `load_combo_detail(...)`, `load_equity_curve(...)` from `details/{id}.json.gz` trades

- [ ] **Step 2: Unit-test readers** via monkeypatched `StoragePaths.backtest_root` pointing at fixture dir

---

### Task RUI-T5: Research HTTP routes (read-only)

**Files:**
- Create: `packages/ck-web/src/ck_web/routes/research.py`
- Create: `packages/ck-web/tests/test_research_routes.py`
- Modify: `packages/ck-web/src/ck_web/app.py` — move inline research handlers to router; register

**Routes:**
- `GET /api/research/lanes/{lane}/runs/{run_id}` — period/is/oos
- `GET /api/research/lanes/{lane}/runs/{run_id}/combos` — pagination + sort
- `GET /api/research/lanes/{lane}/runs/{run_id}/combos/{combo_id}`
- `GET /api/research/lanes/{lane}/runs/{run_id}/combos/{combo_id}/equity`

- [ ] **Step 1: Failing route tests** with fixture SSD root

```bash
uv run pytest packages/ck-web/tests/test_research_routes.py -v
```

- [ ] **Step 2: Implement routes; extend existing `list_runs` with window fields**

- [ ] **Step 3: Contract test** — ensure `packages/ck-web` import matrix still forbids `ck_research`

```bash
uv run pytest tests/contract/ -k web -v
```

---

### Task RUI-T6: Research UI master-detail shell

**Files:**
- Replace: `packages/ck-web/src/ck_web/templates/research.html`
- Modify: `packages/ck-web/src/ck_web/templates/dashboard.html`, `trade.html` — nav highlight
- Modify: `packages/ck-web/tests/test_web_routes.py`

**UI (spec §2.2, §7):**
- Left: lane + run list (fetch `/api/research/lanes`, `/runs`)
- Top cards: Period / IS / OOS
- Combo table: server sort (`sort=oos_sharpe`), pagination, row checkbox
- Placeholder compare drawer (expand/collapse only in this task)
- Style: reuse `/trade` CSS variables

- [ ] **Step 1: Smoke test** `GET /research` returns 200 and contains `combo-table`

- [ ] **Step 2: Manual check** with real SSD run if mounted; else fixture-backed dev

---

## Phase RUI-2 — Compare drawer + IC + marginal + deep-dive panel + jobs

### Task RUI-T7: Job runner infrastructure

**Files:**
- Create: `packages/ck-research/src/ck_research/jobs.py`
- Create: `packages/ck-web/src/ck_web/job_runner.py` (subprocess spawn + job json paths under `runtime/research/jobs/`)
- Modify: `packages/ck-web/src/ck_web/routes/research.py`
- Create: `packages/ck-web/tests/test_research_jobs.py`

- [ ] **Step 1: Failing test** — `POST /api/research/jobs` type `enrich_run` creates pending json; poll returns done/failed

- [ ] **Step 2: Implement** spawn `.venv/bin/python -m ck_research enrich-run ...` in background thread/subprocess; update job file on exit

- [ ] **Step 3: `GET /api/research/jobs/{job_id}`**

```bash
uv run pytest packages/ck-web/tests/test_research_jobs.py -v
```

---

### Task RUI-T8: Compare drawer (metrics + ECharts equity)

**Files:**
- Modify: `packages/ck-web/src/ck_web/templates/research.html`
- Modify: `packages/ck-web/tests/test_research_routes.py`

- [ ] **Step 1: Bottom drawer** — max 4 combos; parallel fetch equity endpoints; table IS/OOS metrics side-by-side

- [ ] **Step 2: ECharts** normalized NAV lines (start=1.0); reuse CDN from trade.html

- [ ] **Step 3: Test** route test for multi-equity JSON shape (single combo equity series length > 0)

---

### Task RUI-T9: Lightweight IC analyzer

**Files:**
- Create: `packages/ck-research/src/ck_research/analyze/ic.py`
- Create: `packages/ck-research/tests/test_ic.py`
- Modify: `packages/ck-research/src/ck_research/__main__.py`

- [ ] **Step 1: Failing test** — synthetic panel + signal → `ic_mean`, `ic_ir`, `quintile_spread`

- [ ] **Step 2: CLI** `ck-research analyze ic --lane --run-id --combo-id` writes `{run_dir}/analysis/ic_{combo_id}.json`

- [ ] **Step 3: Web** `GET .../combos/{id}/ic` reads analysis file

```bash
uv run pytest packages/ck-research/tests/test_ic.py packages/ck-web/tests/test_research_routes.py -v
```

---

### Task RUI-T10: Marginal contribution (leave-one-out)

**Files:**
- Create: `packages/ck-research/src/ck_research/analyze/marginal.py`
- Create: `packages/ck-research/tests/test_marginal.py`

- [ ] **Step 1: Test** — 3-factor combo mock → removing one factor changes metrics dict

- [ ] **Step 2: CLI** `ck-research analyze marginal --lane --run-id --combo-id` (cache under `analysis/marginal_{combo_id}.json`)

- [ ] **Step 3: Expose via** `GET .../combos/{id}` detail payload field `marginal` (web reads json file)

---

### Task RUI-T11: deep_dive batch CLI

**Files:**
- Modify: `packages/ck-research/src/ck_research/deep_dive.py`
- Modify: `packages/ck-research/tests/test_deep_dive.py`
- Modify: `packages/ck-research/src/ck_research/__main__.py`

- [ ] **Step 1: Add** `--add-factors rsi_14,momentum_20` (comma-separated) loop evaluate + KB append

- [ ] **Step 2: Job type** `deep_dive_batch` in job runner

- [ ] **Step 3: Tests PASS**

```bash
uv run pytest packages/ck-research/tests/test_deep_dive.py -v
```

---

### Task RUI-T12: Deep-dive slide-out panel (stats only)

**Files:**
- Modify: `packages/ck-web/src/ck_web/templates/research.html`

- [ ] **Step 1: Row click** opens right panel: factors, IS/OOS metrics, marginal bars, IC summary, «Run IC» / «Run marginal» job buttons if files missing

- [ ] **Step 2: deep_dive history** — list runs where `manifest.mode=deep_dive` and `base_combo_id` matches (filter client-side or add API query param)

- [ ] **Step 3: Alphalens TBD placeholder** — disabled button + tooltip per spec §5.3

---

## Phase RUI-3 — DeepSeek LLM advise

### Task RUI-T13: DeepSeek client port

**Files:**
- Create: `packages/ck-research/src/ck_research/llm/deepseek.py`
- Create: `packages/ck-research/src/ck_research/llm/__init__.py`
- Create: `packages/ck-research/tests/test_llm_deepseek.py`
- Create: `config/research/llm.yaml`
- Modify: `config/env/.env.example`

**Reference (read-only):** `quant-engine/quant_engine/auto_research/explorer.py`

- [ ] **Step 1: Port** `_call_llm`, retry, JSON schema; new method `advise(combo_context) -> dict` per spec §6.4

- [ ] **Step 2: Mock test** — patch OpenAI client; no network

- [ ] **Step 3: Integration test** — `@pytest.mark.skipif(not os.getenv("DEEPSEEK_API_KEY"))` optional

```bash
uv run pytest packages/ck-research/tests/test_llm_deepseek.py -v
```

---

### Task RUI-T14: llm advise CLI + job

**Files:**
- Modify: `packages/ck-research/src/ck_research/__main__.py`
- Modify: `packages/ck-research/src/ck_research/jobs.py`

- [ ] **Step 1: CLI** `ck-research llm advise --lane --run-id --combo-id` — gathers metrics, IC, marginal, factor pool; writes `runtime/research/llm/{job_id}.json`

- [ ] **Step 2: Job type** `llm_advise`; web poll returns advise payload

- [ ] **Step 3: Provider off** — `llm.yaml provider: off` exits 0 with empty suggestions

---

### Task RUI-T15: LLM panel in UI

**Files:**
- Modify: `packages/ck-web/src/ck_web/templates/research.html`

- [ ] **Step 1: «Analyze» button** → POST job → poll → render `weight_notes`, `add_factors` checkboxes

- [ ] **Step 2: «Run selected deep_dives»** → `deep_dive_batch` job; show progress + link new combos in history list

- [ ] **Step 3: Error state** when `DEEPSEEK_API_KEY` missing — inline message, stats panel still works

---

## Phase RUI-4 — Weight optimize + Run compare modal

### Task RUI-T16: weighted_composite + grid optimizer

**Files:**
- Modify: `packages/ck-research/src/ck_research/scoring.py`
- Create: `packages/ck-research/src/ck_research/optimize/weights.py`
- Create: `packages/ck-research/tests/test_weight_optimize.py`

**Acceptance:** Spec §5.4 — step 0.1 simplex grid; optimize IS Sharpe only; report OOS for display.

- [ ] **Step 1: Failing test** — 3-factor toy data → best weights beat equal-weight IS sharpe or tie

- [ ] **Step 2: CLI** `ck-research optimize weights --lane --run-id --combo-id`

- [ ] **Step 3: Job type** `weight_optimize`; output `analysis/weights_{combo_id}.json`

```bash
uv run pytest packages/ck-research/tests/test_weight_optimize.py -v
```

---

### Task RUI-T17: Weight optimize UI block

**Files:**
- Modify: `packages/ck-web/src/ck_web/templates/research.html`
- Modify: `packages/ck-web/src/ck_web/routes/research.py` — serve weights json

- [ ] **Step 1: Panel section** — equal vs optimized weights table; disclaimer «OOS not used in search»

- [ ] **Step 2: Optimize button** → job → refresh panel

---

### Task RUI-T18: Run compare modal

**Files:**
- Modify: `packages/ck-web/src/ck_web/routes/research.py`
- Modify: `packages/ck-web/src/ck_web/templates/research.html`
- Modify: `packages/ck-web/tests/test_research_routes.py`

- [ ] **Step 1: Extend** `GET /api/research/lanes/{lane}/runs/compare?run_a=&run_b=` — top-5 combos by oos_sharpe each, audit status, n_combos

- [ ] **Step 2: Modal UI** in research page toolbar (secondary path)

- [ ] **Step 3: Keep** legacy `/compare` page or redirect link to new modal

---

## Phase RUI-5 — Alphalens (TBD stub only)

### Task RUI-T19: Alphalens placeholder + roadmap hook

**Spec:** §5.3 — no Alphalens package in this phase.

**Files:**
- Modify: `docs/superpowers/specs/2026-06-14-research-web-ui-design.md` — only if acceptance criteria need ID
- Modify: `packages/ck-web/src/ck_web/templates/research.html` — already disabled in T12

- [ ] **Step 1: Document** in `docs/OPERATIONS.md` one line: full Alphalens deferred to RUI-5 future branch

- [ ] **Step 2: Optional CLI stub** `ck-research analyze alphalens` prints «Not implemented — see spec §5.3» exit 2

---

## Final integration

### Task RUI-T20: CI + PROJECT memory

**Files:**
- Modify: `docs/superpowers/memory/PROJECT.md`
- Modify: `docs/superpowers/memory/TASK-LEDGER.md` (as tasks complete)

- [ ] **Step 1: Full CI**

```bash
bash scripts/ci.sh
```

- [ ] **Step 2: Update PROJECT.md** — S15 Research Web UI → Complete when merged

- [ ] **Step 3: Manual acceptance checklist**
  - [ ] 715-combo run paginates and sorts by `oos_sharpe`
  - [ ] Compare drawer shows 2 combos NAV overlay
  - [ ] Deep-dive IC + LLM advise + batch deep_dive on tier1 combo
  - [ ] Weight optimize returns weights json
  - [ ] Run compare modal works for two e2e runs

---

## Dependency graph

```text
RUI-T1 → T2 → T3
T3,T4 → T5 → T6
T7 → T8, T11, T14, T17
T9,T10 → T12
T13 → T14 → T15
T16 → T17
T5 → T18
T12 → T19
All → T20
```

---

## Execution choice

After plan approval:

1. **Subagent-driven (recommended)** — use `ck-platform-subagent` skill; one task per worktree; TASK-LEDGER + `ci.sh` gate per task.
2. **Inline in main session** — execute RUI-T1…T6 first for usable UI shell, then iterate phases.
