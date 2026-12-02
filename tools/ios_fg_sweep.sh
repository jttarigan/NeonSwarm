#!/bin/bash
# Core ML latency sweep of the candidate fusion cores on a paired iPhone (no training needed: random weights).
# Usage: DEVICE=<id|name> tools/ios_fg_sweep.sh [sweep dir, default build/fg_sweep]
#   1. (once, on the Mac) cd training && .venv/bin/python -m nsfg.cost_sweep   → build/fg_sweep/*.mlmodelc + sweep.json
#   2. this script: copies the compiled cores into the app's Documents/fg_sweep (devicectl), then runs the PRIMER job
#      with -fgLatencySweep 1: the app times every core (cpuAndNeuralEngine / all / cpuAndGPU, IOSurface tensors) with
#      the view paused before the suite starts → results/ios/NeonSwarmResults/<runId>/fg_sweep.json.
# Wired is fine (timing only).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${1:-$ROOT/build/fg_sweep}"
BUNDLE_ID=com.neonswarm.research
[ -f "$SRC/sweep.json" ] || { echo "no $SRC/sweep.json — run: (cd training && .venv/bin/python -m nsfg.cost_sweep)"; exit 1; }
: "${DEVICE:?set DEVICE=<CoreDevice id|UDID|name> (xcrun devicectl list devices)}"
STAGE="$(mktemp -d -t neonswarm-sweep)"; trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/fg_sweep"
cp -R "$SRC"/*.mlmodelc "$SRC/sweep.json" "$STAGE/fg_sweep/"
echo "staged $(ls -d "$STAGE"/fg_sweep/*.mlmodelc | wc -l | tr -d ' ') cores ($(du -sh "$STAGE/fg_sweep" | cut -f1))"
# The app must already be installed (any earlier ios_device_run.sh); ios_device_run.sh below re-installs it as an
# upgrade, which keeps the data container and therefore Documents/fg_sweep.
xcrun devicectl device copy to --device "$DEVICE" --domain-type appDataContainer --domain-identifier "$BUNDLE_ID" \
  --source "$STAGE/fg_sweep" --destination Documents/fg_sweep --remove-existing-content true
PRIMER=0 EXTRA_SECONDS=900 APP_ARGS="-fgLatencySweep 1 ${APP_ARGS:-}" "$ROOT/tools/ios_device_run.sh" PRIMER
