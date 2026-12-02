#!/bin/bash
# Copies benchmark results out of the app container into ./results/.
# Usage: tools/pull_results.sh sim ["iPhone 17"]      (Simulator)
#        tools/pull_results.sh device <device-id>     (physical iPhone via devicectl → results/ios/NeonSwarmResults/<runId>/,
#                                                      the same tree tools/ios_device_run.sh fills)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUNDLE_ID=com.neonswarm.research
OUT="$ROOT/results"
mkdir -p "$OUT"
case "${1:-sim}" in
  sim)
    DEV="${2:-iPhone 17}"
    C=$(xcrun simctl get_app_container "$DEV" "$BUNDLE_ID" data)
    rsync -a "$C/Documents/NeonSwarmResults/" "$OUT/"
    ;;
  device)
    [ -n "${2:-}" ] || { echo "usage: $0 device <CoreDevice id|UDID|name>  (xcrun devicectl list devices)"; exit 2; }
    OUT="$ROOT/results/ios/NeonSwarmResults"; mkdir -p "$OUT"
    TMP="$(mktemp -d -t neonswarm-pull)"; trap 'rm -rf "$TMP"' EXIT; mkdir -p "$TMP/pull"
    # Stage then merge, so runs land in $OUT/<runId>/ whether devicectl copies the directory or its contents.
    xcrun devicectl device copy from --device "$2" --domain-type appDataContainer --domain-identifier "$BUNDLE_ID" \
      --source Documents/NeonSwarmResults --destination "$TMP/pull" --quiet
    SRC="$TMP/pull"; [ -d "$SRC/NeonSwarmResults" ] && SRC="$SRC/NeonSwarmResults"
    rsync -a "$SRC/" "$OUT/"
    ;;
  *) echo "usage: $0 sim|device [name-or-id]"; exit 2 ;;
esac
echo "results in $OUT:"; ls -t "$OUT" | head
