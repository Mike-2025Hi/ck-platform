#!/usr/bin/env bash
# Backward-compatible alias — use scripts/launchd/ckplatform-market
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
exec "$ROOT/scripts/launchd/ckplatform-market"
