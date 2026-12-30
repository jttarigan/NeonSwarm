#!/bin/bash
# NNAPI latency sweep of the candidate fusion cores on the connected Android phone (no training needed: random weights).
# Usage: tools/android_fg_sweep.sh [sweep dir, default build/fg_sweep]   (ANDROID_SERIAL picks the phone)
#   1. (once, on the Mac) cd training && .venv/bin/python -m nsfg.cost_sweep   → build/fg_sweep/*.json + *.bin + sweep.json
#   2. this script: pushes the manifests + weights to the app's external files dir (fg_sweep/), then runs the PRIMER
#      job with --ez fgLatencySweep true: before the suite the app compiles every core for the accelerator the FUSION
#      path would use (no CPU fallback) and times it → results/android/NeonSwarmResults/<runId>/fg_sweep.json.
# USB is fine (timing only). Builds and installs the APK first unless NO_INSTALL=1 (android_run.sh).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${1:-$ROOT/build/fg_sweep}"
PKG=com.neonswarm.research
ADB="${ANDROID_HOME:-$HOME/Library/Android/sdk}/platform-tools/adb"
[ -f "$SRC/sweep.json" ] || { echo "no $SRC/sweep.json — run: (cd training && .venv/bin/python -m nsfg.cost_sweep)"; exit 1; }
DST=/sdcard/Android/data/$PKG/files/fg_sweep
"$ADB" shell rm -rf "$DST" && "$ADB" shell mkdir -p "$DST"
for f in "$SRC"/*.json "$SRC"/*.bin; do "$ADB" push "$f" "$DST/" >/dev/null; done
echo "pushed $(ls "$SRC"/*.bin | wc -l | tr -d ' ') cores to $DST"
PRIMER=0 APP_ARGS="--ez fgLatencySweep true ${APP_ARGS:-}" "$ROOT/tools/android_run.sh" PRIMER
