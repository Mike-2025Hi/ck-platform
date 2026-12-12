---
name: ck-platform-dev
description: >-
  Develop ck-platform greenfield quant monorepo. Use when implementing or
  reviewing ck-* packages, research lanes, ingest/market/sim/web, validation,
  or when the workspace is ck-platform.
---

# ck-platform development

## Before coding

1. Read `docs/superpowers/memory/PROJECT.md` for current phase and locked decisions.
2. Read relevant sections of `docs/superpowers/specs/2026-06-13-platform-decouple-design.md`.
3. Follow task order in `docs/superpowers/plans/2026-06-13-ck-platform-greenfield.md`.

## Hard rules

- **Do not** modify `quant-engine` or `import quant_engine` in ck-platform.
- **Do not** add cross-layer imports (Web → research/data; sim → research).
- **Do not** embed ingest/market schedulers in `ck-web` lifespan.
- Shared execution: `ck_contracts.execution` only; research and sim must share `execution_rules_hash()`.
- Logs on SSD via `CK_SSD_ROOT`; code on internal disk (spec §2.3).
- Tests: TDD for new behavior; run `uv run pytest` before claiming done.

## Package map

| Package | Role |
|---------|------|
| `ck-contracts` | paths, logging, execution, schemas |
| `ck-data` | ingest, backfill, warehouse, cleaner |
| `ck-validate` | L3 audit, promotion gate |
| `ck-research` | lanes, grid, worker |
| `ck-sim` | score, multi-account sim |
| `ck-market` | quotes feed |
| `ck-logd` | log quota daemon |
| `ck-web` | thin read-only API |

## Implementation waves (spec §17)

- **Wave 0:** S0–S6 in greenfield plan
- **Wave 1 (v0.1.0):** R-02, R-01, R-04, R-05, R-07, R-24 + RB1–RB3
- **Wave 2+:** see spec §17.4

## When stuck

Update `docs/superpowers/memory/PROJECT.md` changelog if a new decision is locked.
