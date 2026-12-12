#!/usr/bin/env bash
# Backward-compatible alias — use scripts/serve_web.sh
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
exec "$ROOT/scripts/serve_web.sh" "$@"
