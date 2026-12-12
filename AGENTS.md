# Agent guide — ck-platform

## Start here

1. `docs/superpowers/memory/PROJECT.md` — current phase and decisions
2. `docs/superpowers/specs/2026-06-13-platform-decouple-design.md` — architecture
3. `docs/superpowers/plans/2026-06-13-ck-platform-greenfield.md` — implementation tasks

## Skills (`.cursor/skills/`)

| Skill | Use |
|-------|-----|
| `ck-platform-dev` | Implementation, review, debugging in this repo |
| `ck-platform-writing-plans` | Spec approved → write plan before code |
| `ck-platform-subagent` | Subagent task loop + TASK-LEDGER + ci gate |

## Constraints

- Greenfield only; `quant-engine` is read-only reference.
- Monorepo packages `ck-*`; cross-layer via `ck-contracts` only.
- Data on `CK_SSD_ROOT`; never commit `.env` or `runtime/`.

## Verification

```bash
bash scripts/ci.sh
```
