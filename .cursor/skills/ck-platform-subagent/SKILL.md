---
name: ck-platform-subagent
description: >-
  Execute ck-platform plan tasks via subagent-driven-development: worktree,
  implementer, spec review, code review, TASK-LEDGER updates, and ci.sh gate.
---

# ck-platform — subagent-driven development

Requires: superpowers **subagent-driven-development**, **using-git-worktrees**, **verification-before-completion**.

## Before any task

1. Read `docs/superpowers/memory/PROJECT.md` and `docs/superpowers/memory/TASK-LEDGER.md`.
2. Create worktree branch: `feature/s0-task-N` (or current phase).
3. Extract **full task text** from `docs/superpowers/plans/2026-06-13-ck-platform-greenfield.md` — do not make subagent read the plan file.

## Per-task loop (strict order)

1. **Implementer subagent** — TDD, minimal diff, no `quant_engine` imports.
2. **Spec reviewer** — map to spec § and plan checkboxes; cite acceptance IDs (A*, L*, VA*, RB*, etc.).
3. **Code quality reviewer** — only after spec ✅.
4. Run **`bash scripts/ci.sh`** — paste summary in task notes.
5. Update **TASK-LEDGER** row: commit SHA, Spec OK, Quality OK.
6. Update **PROJECT.md** changelog if phase/decision changed.
7. Commit when user requested or plan task says commit (one task → one commit).

## Definition of Done (every task)

- [ ] Failing test written first where applicable
- [ ] `bash scripts/ci.sh` exits 0
- [ ] No forbidden cross-package imports (spec §6)
- [ ] TASK-LEDGER row updated
- [ ] No claim of DONE without pytest/ruff output

## Forbidden

- Parallel implementer subagents on same branch
- Code quality review before spec review passes
- Skipping `scripts/ci.sh`
- Modifying `quant-engine` for ck-platform work

## Implementer prompt template

```markdown
You implement ck-platform plan Task N only.

Repo: ~/Projects/ck-platform
Branch: feature/s0-task-N

## Task (full text)
[paste from plan]

## Spec sections
[paste relevant §]

## Rules
- TDD; run `bash scripts/ci.sh` before reporting DONE
- Only touch files listed in task
- Depend only via ck-contracts cross-layer rules

## Report status
DONE | DONE_WITH_CONCERNS | NEEDS_CONTEXT | BLOCKED
Include pytest summary.
```
