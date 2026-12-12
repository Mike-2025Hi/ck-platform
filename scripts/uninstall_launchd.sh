#!/usr/bin/env bash
set -euo pipefail
DEST="$HOME/Library/LaunchAgents"
_domain="gui/$(id -u)"
for f in ingest market valuation sim; do
  plist="$DEST/com.ckplatform.$f.plist"
  [[ -f "$plist" ]] || continue
  launchctl bootout "$_domain" "$plist" 2>/dev/null || launchctl unload "$plist" 2>/dev/null || true
  rm -f "$plist"
done
echo "Unloaded com.ckplatform.{ingest,market,valuation,sim}"
