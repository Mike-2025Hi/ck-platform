# ck-platform

Greenfield quant platform: layered isolation (data / research / validate / sim / web), Research Lanes, three-layer validation.

## Layout

- Clone this repo to `~/Projects/ck-platform` (**internal disk**).
- Set `CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data` for runtime data (warehouse, backtest, logs).
- Do **not** place the Git repository inside the SSD data directory.

## Spec & plan

Design and implementation docs live in this repo:

- [docs/superpowers/specs/2026-06-13-platform-decouple-design.md](docs/superpowers/specs/2026-06-13-platform-decouple-design.md)
- [docs/superpowers/plans/2026-06-13-ck-platform-greenfield.md](docs/superpowers/plans/2026-06-13-ck-platform-greenfield.md)
- [docs/superpowers/README.md](docs/superpowers/README.md) — index
- [AGENTS.md](AGENTS.md) — agent entry point

## Quick start (S0)

```bash
cd ~/Projects/ck-platform
cp config/env/.env.example .env   # optional
uv sync
bash scripts/ci.sh
uv run ck-logd serve --config config/logd/quota.yaml --once
```

## Environment

```bash
CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data
CK_LOCAL_ROOT=./runtime
```
