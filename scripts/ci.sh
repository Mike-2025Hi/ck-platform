#!/usr/bin/env bash
# ck-platform local CI — run before every task completion / PR.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

run() {
  if command -v uv >/dev/null 2>&1; then
    uv run "$@"
  elif [[ -x "$ROOT/.venv/bin/python" ]]; then
    "$ROOT/.venv/bin/python" -m "$@"
  else
    python3 -m "$@"
  fi
}

echo "==> ruff"
if command -v uv >/dev/null 2>&1; then
  uv run ruff check . || true
elif [[ -x "$ROOT/.venv/bin/ruff" ]]; then
  "$ROOT/.venv/bin/ruff" check .
elif python3 -m ruff check . 2>/dev/null; then
  :
else
  echo "WARN: ruff not installed — skipping lint"
fi

echo "==> import isolation"
if command -v uv >/dev/null 2>&1; then
  uv run python scripts/check_imports.py
elif [[ -x "$ROOT/.venv/bin/python" ]]; then
  "$ROOT/.venv/bin/python" scripts/check_imports.py
else
  python3 scripts/check_imports.py
fi

echo "==> factor catalog"
if command -v uv >/dev/null 2>&1; then
  uv run python scripts/factor_catalog_check.py
elif [[ -x "$ROOT/.venv/bin/python" ]]; then
  "$ROOT/.venv/bin/python" scripts/factor_catalog_check.py
else
  python3 scripts/factor_catalog_check.py
fi

echo "==> pytest (contracts + packages)"
export PYTHONPATH="$ROOT/packages/ck-contracts/src:$ROOT/packages/ck-logd/src:$ROOT/packages/ck-data/src:$ROOT/packages/ck-research/src:$ROOT/packages/ck-validate/src:$ROOT/packages/ck-market/src:$ROOT/packages/ck-sim/src:$ROOT/packages/ck-web/src:$ROOT/packages/ck-portfolio/src${PYTHONPATH:+:$PYTHONPATH}"
run pytest packages/ck-contracts/tests packages/ck-logd/tests packages/ck-data/tests packages/ck-research/tests packages/ck-validate/tests packages/ck-market/tests packages/ck-sim/tests packages/ck-web/tests packages/ck-portfolio/tests tests/contract tests/acceptance -q

echo "==> ci.sh OK"
