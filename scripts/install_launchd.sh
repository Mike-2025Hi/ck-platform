#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$HOME/Library/LaunchAgents"
SSD="${CK_SSD_ROOT:-/Volumes/OWC4T/ck-platform-data}"

if [[ ! -d "$SSD" ]]; then
  echo "ERROR: CK_SSD_ROOT not mounted: $SSD" >&2
  echo "Mount the SSD or export CK_SSD_ROOT=/path/to/data" >&2
  exit 1
fi

mkdir -p "$DEST"
mkdir -p "$SSD/logs/data/ingest" "$SSD/logs/data/valuation" "$SSD/logs/market" "$SSD/logs/sim"

_domain="gui/$(id -u)"

_load_plist() {
  local plist="$1"
  launchctl bootout "$_domain" "$plist" 2>/dev/null || launchctl unload "$plist" 2>/dev/null || true
  if launchctl bootstrap "$_domain" "$plist" 2>/dev/null; then
    return 0
  fi
  launchctl load "$plist"
}

for f in ingest market valuation sim; do
  src="$ROOT/deploy/launchd/com.ckplatform.$f.plist"
  if [[ ! -f "$src" ]]; then
    echo "ERROR: missing template $src" >&2
    exit 1
  fi
  dest="$DEST/com.ckplatform.$f.plist"
  sed -e "s|\${CK_PLATFORM_ROOT}|$ROOT|g" -e "s|\${CK_SSD_ROOT}|$SSD|g" \
    "$src" > "$dest"
  echo "==> load $dest"
  _load_plist "$dest"
done

echo "Loaded com.ckplatform.{ingest,market,valuation,sim}"
echo "Wrapper logs: ${SSD}/logs/{sim,market,data}/launchd.*.log"
echo "Verify: launchctl list | grep ckplatform"
