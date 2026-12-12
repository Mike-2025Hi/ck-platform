# ck-platform — Superpowers docs

Active design and implementation artifacts for **ck-platform** (greenfield).  
Legacy quant-engine docs are archived for reference only — do not implement against them in this repo.

## Active (source of truth)

| Doc | Path |
|-----|------|
| **Platform architecture v2** | [specs/2026-06-13-platform-decouple-design.md](specs/2026-06-13-platform-decouple-design.md) |
| **Greenfield implementation plan** | [plans/2026-06-13-ck-platform-greenfield.md](plans/2026-06-13-ck-platform-greenfield.md) |
| Tiered storage (prerequisite) | [specs/2026-06-06-tiered-storage-design.md](specs/2026-06-06-tiered-storage-design.md) |
| Multi-strategy context (prerequisite) | [specs/2026-06-02-multi-strategy-platform-design.md](specs/2026-06-02-multi-strategy-platform-design.md) |

## Project memory

Agent-maintained decisions and status: [memory/PROJECT.md](memory/PROJECT.md)

Task execution record: [memory/TASK-LEDGER.md](memory/TASK-LEDGER.md)

## Harness

```bash
bash scripts/ci.sh   # ruff + import matrix + pytest — required before task DONE
```

## Archive

| Path | Note |
|------|------|
| [archive/quant-engine-reference/](archive/quant-engine-reference/) | Copied from old repo; read-only context |

## Workflow

1. **Design change** → edit spec under `specs/`, get approval.
2. **Implementation** → update or add plan under `plans/` (use `.cursor/skills/ck-platform-writing-plans`).
3. **Ship** → follow plan phases S0–S7; Wave 1 (§17) before `v0.1.0`.

Do **not** patch `quant-engine` for new platform work.
