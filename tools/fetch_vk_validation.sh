#!/bin/bash
# Fetches the Khronos Vulkan validation layer for Android (arm64-v8a) into build/vk-validation/jniLibs/ (git-ignored),
# where `./gradlew assembleRelease -PvkValidation` (or `VK_VALIDATION=1 tools/android_run.sh …`) bundles it into the
# APK. The NDK no longer ships the layer. The app enables it only when launched with `--ez vkValidation true`;
# messages go to logcat (tag NeonSwarmVk, prefix "VVL"), which tools/android_run.sh saves as <run>/logcat.txt.
# A validation APK is for correctness only — the layer costs CPU time, never benchmark or measure energy with it.
# Usage: tools/fetch_vk_validation.sh [sdk-version]   (default pinned below; releases: KhronosGroup/Vulkan-ValidationLayers)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VER="${1:-1.4.363.0}"
DIR="$ROOT/build/vk-validation"
SO="$DIR/jniLibs/arm64-v8a/libVkLayer_khronos_validation.so"
if [ -f "$SO" ] && [ "$(cat "$DIR/VERSION" 2>/dev/null)" = "$VER" ]; then echo "already there: $SO ($VER)"; exit 0; fi
mkdir -p "$DIR"
ZIP="$DIR/android-binaries-$VER.zip"
curl -fL --retry 3 -o "$ZIP" "https://github.com/KhronosGroup/Vulkan-ValidationLayers/releases/download/vulkan-sdk-$VER/android-binaries-$VER.zip"
rm -rf "$DIR/unzip" && mkdir -p "$DIR/unzip" && unzip -q "$ZIP" -d "$DIR/unzip"
SRC="$(find "$DIR/unzip" -path '*arm64-v8a/libVkLayer_khronos_validation.so' | head -1)"
[ -n "$SRC" ] || { echo "arm64-v8a/libVkLayer_khronos_validation.so not found in $ZIP"; exit 1; }
mkdir -p "$(dirname "$SO")" && cp "$SRC" "$SO" && echo "$VER" > "$DIR/VERSION"
rm -rf "$DIR/unzip" "$ZIP"
echo "ok: $SO ($VER, $(du -h "$SO" | cut -f1))"
