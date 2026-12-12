# Sim Quotes Freshness Guard — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prevent sim from executing trades on stale `quotes.json`; refresh via subprocess before supervisor, skip on timeout.

**Architecture:** `ck-contracts.quotes_freshness` validates payload age; `ck_sim.quotes_guard` subprocesses `ck-market feed --once` and kickstarts market daemon; `session` + `engine` gate price-dependent trades.

**Tech Stack:** Python 3.11+, uv, ck-contracts, ck-sim, pytest

**Spec:** `docs/superpowers/specs/2026-06-16-sim-quotes-freshness-design.md`

---

### Task 1: `ck-contracts` freshness helper

- [ ] Add `packages/ck-contracts/src/ck_contracts/quotes_freshness.py`
- [ ] Add `packages/ck-contracts/tests/test_quotes_freshness.py`
- [ ] Run: `uv run pytest packages/ck-contracts/tests/test_quotes_freshness.py -q`

### Task 2: Config defaults

- [ ] Add `quotes_max_age_sec` / `quotes_refresh_timeout_sec` to `config/sim/defaults.yaml`

### Task 3: `ck-sim` quotes guard + session hook

- [ ] Add `packages/ck-sim/src/ck_sim/quotes_guard.py`
- [ ] Wire `run_session_once` in `packages/ck-sim/src/ck_sim/session.py`
- [ ] Add tests in `packages/ck-sim/tests/test_quotes_guard.py`
- [ ] Run: `uv run pytest packages/ck-sim/tests/test_quotes_guard.py -q`

### Task 4: Engine defense in depth

- [ ] Gate SL/TP + signals in `packages/ck-sim/src/ck_sim/engine.py`
- [ ] Extend `packages/ck-sim/tests/test_engine_rebalance.py` or new test for stale skip
- [ ] Run: `uv run pytest packages/ck-sim/tests/test_engine_rebalance.py packages/ck-sim/tests/test_stop_take_profit.py -q`

### Task 5: Docs + spec status

- [ ] Update `docs/OPERATIONS.md`, `docs/operations/scheduling.md`
- [ ] Mark spec Approved
- [ ] Run: `bash scripts/ci.sh` (or targeted pytest)
