#!/bin/bash
# Builds the iOS app for the Simulator, installs it on an iPhone 17 simulator,
# launches it, and (optionally) grabs a screenshot.
# Usage: tools/ios_sim_run.sh [DeviceName] [screenshot.png]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEVICE="${1:-iPhone 17}"
SHOT="${2:-}"
DERIVED="$ROOT/build/ios-sim"
BUNDLE_ID=com.neonswarm.research

# Build provenance → C++ core macros (neon_core_build_info → BuildInfo.swift → summary.json "build").
GIT_SHA=$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo unknown)
GIT_BRANCH=$(git -C "$ROOT" rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)
GIT_DIRTY=$([ -n "$(git -C "$ROOT" status --porcelain --untracked-files=no 2>/dev/null)" ] && echo 1 || echo 0)
BUILD_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ)
PROVENANCE=(GCC_PREPROCESSOR_DEFINITIONS="\$(inherited) NEON_GIT_SHA=\\\"$GIT_SHA\\\" NEON_GIT_BRANCH=\\\"$GIT_BRANCH\\\" NEON_GIT_DIRTY=$GIT_DIRTY NEON_BUILD_TIME=\\\"$BUILD_TIME\\\"")
xcodebuild -project "$ROOT/ios/NeonSwarm.xcodeproj" -scheme NeonSwarm -configuration Debug \
  -sdk iphonesimulator -destination "platform=iOS Simulator,name=$DEVICE" \
  -derivedDataPath "$DERIVED" CODE_SIGNING_ALLOWED=NO "${PROVENANCE[@]}" build | tail -3

APP="$DERIVED/Build/Products/Debug-iphonesimulator/NeonSwarm.app"
xcrun simctl boot "$DEVICE" 2>/dev/null || true
open -a Simulator >/dev/null 2>&1 || true
xcrun simctl install "$DEVICE" "$APP"
xcrun simctl terminate "$DEVICE" "$BUNDLE_ID" 2>/dev/null || true
xcrun simctl launch "$DEVICE" "$BUNDLE_ID"
if [ -n "$SHOT" ]; then
  sleep 4
  xcrun simctl io "$DEVICE" screenshot "$SHOT"
  echo "screenshot: $SHOT"
fi
