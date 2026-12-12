#!/usr/bin/env bash
# Prepare market/sim data (optional) and start ck-web (trade + research + compare).
#
# Usage:
#   bash scripts/serve_web.sh
#   PORT=8788 bash scripts/serve_web.sh
#   SKIP_SCORE=1 SKIP_REFRESH=1 bash scripts/serve_web.sh   # web only, no score/quote refresh
#   SKIP_TRADING_SERVICES=1 bash scripts/serve_web.sh     # web only, no sim/market ensure
#
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${PORT:-8787}"

if [[ -f "$ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT/.env"
  set +a
fi

export CK_SSD_ROOT="${CK_SSD_ROOT:-/Volumes/OWC4T/ck-platform-data}"
export CK_LOCAL_ROOT="${CK_LOCAL_ROOT:-$ROOT/runtime}"

echo "==> CK_SSD_ROOT=$CK_SSD_ROOT"
echo "==> CK_LOCAL_ROOT=$CK_LOCAL_ROOT"

if [[ -x "$ROOT/.venv/bin/python" ]]; then
  PYTHON="$ROOT/.venv/bin/python"
elif command -v uv >/dev/null 2>&1; then
  PYTHON="uv run python"
else
  echo "ERROR: .venv not found. Run: uv sync" >&2
  exit 1
fi

run_py() {
  if [[ "$PYTHON" == "uv run python" ]]; then
    uv run python "$@"
  else
    "$PYTHON" "$@"
  fi
}

if [[ ! -d "$CK_SSD_ROOT" ]]; then
  echo "ERROR: CK_SSD_ROOT not mounted: $CK_SSD_ROOT" >&2
  exit 1
fi

if [[ ! -d "$CK_SSD_ROOT/warehouse/daily" && ! -d "$CK_SSD_ROOT/warehouse/archive/daily_pre2020" ]]; then
  echo "ERROR: no warehouse daily data under $CK_SSD_ROOT" >&2
  echo "Hint: run bash scripts/bootstrap_platform.sh" >&2
  exit 1
fi

mkdir -p "$CK_LOCAL_ROOT"

if [[ "${SKIP_TRADING_SERVICES:-0}" != "1" ]]; then
  echo "==> ensure trading services (sim + market)"
  bash "$ROOT/scripts/ensure_trading_services.sh"
fi

if [[ "${SKIP_SCORE:-0}" != "1" ]]; then
  echo "==> score-batch (all accounts)"
  run_py -m ck_sim score-batch --all
else
  echo "==> SKIP_SCORE=1 — using existing runtime/scores"
fi

if [[ "${SKIP_REFRESH:-0}" != "1" ]]; then
  echo "==> refresh quotes (tracked universe)"
  run_py -m ck_market refresh --tracked
else
  echo "==> SKIP_REFRESH=1 — using existing runtime/market/quotes.json"
fi

if pids="$(lsof -t -iTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true)"; then
  if [[ -n "$pids" ]]; then
    echo "==> stop existing web on port $PORT (pid $pids)"
    kill $pids 2>/dev/null || true
    sleep 0.5
  fi
fi

BASE="http://127.0.0.1:$PORT"
echo "==> ck-web starting on $BASE"
echo "    trade    $BASE/trade"
echo "    research $BASE/research"
echo "    compare  $BASE/compare"
echo "    sim      $BASE/sim"

APP_DIR="$ROOT/packages/ck-web/src"
if [[ "$PYTHON" == "uv run python" ]]; then
  exec uv run python -m uvicorn ck_web.app:app \
    --host 127.0.0.1 --port "$PORT" --app-dir "$APP_DIR"
else
  exec "$PYTHON" -m uvicorn ck_web.app:app \
    --host 127.0.0.1 --port "$PORT" --app-dir "$APP_DIR"
fi
