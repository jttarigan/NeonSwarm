#!/bin/bash
# Mac-side harness for the frame-generation passes: builds tools/fgbench (the app's FrameGen.metal + the 93278f7
# passes frozen as fgPrepRef/fgPackRef/fgComposeRef), runs both chains on the same synthetic frames, checks the NPU
# input and the generated image bit for bit, and times every pass on this Mac's GPU.
# Mac timings are relative only (the M5 has ~4x the iPhone 12's bandwidth) — confirm a win on the phones.
# Usage: tools/fg_pack_bench.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/build/fgbench"; mkdir -p "$OUT"
xcrun -sdk macosx metal -O3 -I "$ROOT/ios/NeonSwarm/Rendering" -c "$ROOT/tools/fgbench/FgBench.metal" -o "$OUT/FgBench.air"
xcrun -sdk macosx metallib "$OUT/FgBench.air" -o "$OUT/FgBench.metallib"
swiftc -O -import-objc-header "$ROOT/ios/NeonSwarm/Rendering/ShaderTypes.h" "$ROOT/tools/fgbench/main.swift" -o "$OUT/fgbench"
"$OUT/fgbench" "$OUT/FgBench.metallib" "$@"
