---
name: ck-platform-writing-plans
description: >-
  Write implementation plans for ck-platform features. Use when adding a new
  capability, phase, or Wave item after updating the spec — before writing code.
---

# ck-platform — writing plans

Based on superpowers **writing-plans**, scoped to this repo.

## When to use

- New feature or Wave item (spec §17 `R-xx`) needs a task breakdown.
- Spec section approved but no plan tasks yet.
- Splitting a large change into reviewable PR-sized steps.

## Before writing

1. Read `docs/superpowers/specs/2026-06-13-platform-decouple-design.md` (relevant §).
2. Check `docs/superpowers/plans/2026-06-13-ck-platform-greenfield.md` — extend it or add a dated sub-plan.
3. Read `docs/superpowers/memory/PROJECT.md` — do not contradict locked decisions.

## Save location

```
docs/superpowers/plans/YYYY-MM-DD-<feature-name>.md
```

For core platform work, **prefer appending tasks** to `2026-06-13-ck-platform-greenfield.md` (phases S7–S10, Wave 2–4) instead of orphan plans.

## Required plan header

```markdown
# [Feature Name] Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** [One sentence]

**Architecture:** [2-3 sentences — name ck-* packages, no cross-imports]

**Tech Stack:** Python 3.11+, uv workspace, ck-contracts, pytest, ...

**Spec:** docs/superpowers/specs/... (section §)

---
```

## ck-platform task rules

- Every task lists **exact paths** under `packages/ck-*`, `config/`, `tests/`.
- Include **failing test first** with exact `uv run pytest ...` command.
- Reference spec acceptance IDs (A*, L*, VA*, DA*, SA*, RB*) when applicable.
- No placeholders (`TBD`, `implement later`).
- End each task with optional commit step; user must request commits explicitly.
- Map new checks to `ck-validate` check IDs (T/D/S/L/O/E/C/P/R) per spec §15.

## Self-review checklist

1. Every spec requirement → at least one task.
2. No new cross-package imports violating spec §6.
3. Data changes → L1 cleaner + schema version in contracts if warehouse changes.
4. Sim/research execution changes → E1 parity test mentioned.

## After saving

Offer execution choice (subagent-driven vs inline) per writing-plans skill.

Update `docs/superpowers/memory/PROJECT.md` if phase or wave status changes.
