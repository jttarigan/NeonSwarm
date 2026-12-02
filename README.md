# Procedural Neon Swarm

Mobile-first, top-down, particle-heavy survivors-like built **natively** (no game
engine). It doubles as a deterministic graphics benchmark for evaluating frame
generation / interpolation on mobile hardware (Apple Neural Engine via Core ML,
MetalFX, native rendering as control).

> Working title only — nothing in the code depends on the name.

Code, model and summary data for the paper "NPU Frame Generation for Phone Games: Cost, Pacing, and Energy"
(J. T. Tarigan, submitted). MIT licence. `data/summaries/` holds one `summary.json` per benchmark job (device, build,
pacing, GPU/NPU time, power); `data/analysis/`, `data/policy/` and `data/quality/` hold the analysis tables and cost
tables. Raw per-frame CSVs, traces and captures are not included (size).

## Layout

```
core/      Portable C++17 simulation with a C ABI (neon_core.h). No platform deps.
           Player, enemies, weapon, projectiles, particles, spawner, autopilot,
           deterministic PRNG streams + math, state/event hashing, workload presets,
           benchmark-config JSON. Host tests + headless runner.
configs/   Benchmark run definitions (bench-*.json), bundled into the app.
ios/       Swift + Metal app (UIKit shell, instanced SDF renderer, virtual joystick,
           Research Mode: BenchmarkRunner + per-frame CSV logging via `-benchmark`).
results/   Pulled run outputs (git-ignored): <runId>/<nn-testId>/{frames.csv,summary.json,config.json}
           (simulator: results/<runId>, iPhone: results/ios/NeonSwarmResults/<runId>,
           Android: results/android/NeonSwarmResults/<runId>)
runtime/   Shared C++ runtime: fixed-step session, frame log (CSV), benchmark runner
           (same output schema as the Swift runner). Host-tested; used by Android.
android/   Kotlin shell + JNI + Vulkan renderer (mirrors the Metal one) over core/ + runtime/.
training/  PyTorch frame-generation model: capture-dataset reader, training, NPU export, runtime check.
models/    The frame-generation model both apps bundle (models/fg ← tools/deploy_fg_model.sh <run>).
tools/     Build/run helpers (iOS simulator + iPhone, Android; result pull + summary table).
docs/      Architecture notes.
```

## Build & run

### Core tests (host, no dependencies beyond clang)
```sh
cd core && make test              # determinism suite
./build/neon_headless 12345 30    # 30 s headless run, per-second stats + hashes
```

### Host benchmark run (same JSON the app uses)
```sh
core/build/neon_headless --config configs/bench-S2P2.json      # prints per-second stats + hashes
core/build/neon_headless --print-config                        # every field with defaults
```

### Android (Poco X6 or any arm64 device with Vulkan 1.1, Android 11+)
```sh
export JAVA_HOME=~/tools/jdk-17.0.20.1+1/Contents/Home ANDROID_HOME=~/Library/Android/sdk
cd android && ./gradlew assembleRelease && adb install -r app/build/outputs/apk/release/app-release.apk   # release: debug is -O0
adb shell am start -n com.neonswarm.research/.MainActivity                      # Game Mode
adb shell am start -n com.neonswarm.research/.MainActivity \
    --es benchmark S2P2,S2P2-r30p60 --ez exitWhenDone true                    # Research Mode
adb pull /sdcard/Android/data/com.neonswarm.research/files/NeonSwarmResults results/android
```
Toolchain used: JDK 17 (Temurin) + Android cmdline-tools, platform 35, NDK 27.2, CMake 3.22.1 —
all user-level (no Android Studio needed). `runtime/`: `make test` runs the runner on the host.

### iOS (iPhone via CoreDevice — paired once over USB, then USB or same-Wi‑Fi)
```sh
tools/ios_device_run.sh                                                    # Game Mode
tools/ios_device_run.sh S2P2,S2P2-r30p60                                   # Research Mode suite → results/ios/NeonSwarmResults/<runId>/
DEVICE=<id|name> tools/ios_device_run.sh S2P2                              # pick a device (xcrun devicectl list devices)
REPEATS=3 tools/ios_device_run.sh S0P0,S1P1,S2P2,S3P3,S2P4,S2P2-r30p60       # 3 processes, rotated order, PRIMER first
tools/summarize.py results/ios/NeonSwarmResults                            # one-line-per-run table
tools/aggregate.py results/ios/NeonSwarmResults                            # N + median [min-max] per test
```
Needs a signing team in `ios/NeonSwarm.xcodeproj` (automatic signing) and Developer Mode on the phone.
Run energy tests over Wi‑Fi: USB charging contaminates the battery readings.

### iOS (Simulator)
```sh
tools/ios_sim_run.sh "iPhone 17" shot.png                                  # Game Mode
xcrun simctl launch "iPhone 17" com.neonswarm.research \
    -benchmark S0P0,S2P2,S2P2-r30p60 -exitWhenDone 1                       # Research Mode suite
tools/pull_results.sh sim "iPhone 17"                                      # → results/<runId>/
tools/summarize.py results/<runId>                                         # one-line-per-run table
xcrun simctl launch "iPhone 17" com.neonswarm.research -benchmark capture-S2P2 -exitWhenDone 1   # ground truth
tools/capture_tools.py verify results/<runId>/00-CAP-S2P2/capture          # (stats needs: pip3 install --user numpy pillow)
```
Each run: warm-up → measure → freeze at the end tick → write `frames.csv`
(per-frame measured values), `summary.json` (device/build metadata, percentiles,
hashes) and `config.json`. The event/state hashes must equal the host runner's
for the same file (verified: S2P2, 3900 ticks, bit-identical).
or open `ios/NeonSwarm.xcodeproj` in Xcode. Requires the Metal Toolchain
component (`xcodebuild -downloadComponent MetalToolchain`). Running on a device
needs a signing team set in the target.

## Controls
- Touch: floating joystick anywhere on screen. Tap to restart after death.
- Keyboard (Simulator / hardware keyboard): WASD or arrows.
- Developer: three-finger tap or `P` toggles the deterministic autopilot, `R` restarts,
  `1`–`5` apply particle presets P0–P4, `[` / `]` cycle motion presets.

## Status — Milestone 1 (Minimal Playable Arena) ✅ + parts of Milestone 2
- Dark procedural grid arena with glowing bounds, geometric player, smooth camera
- Chaser enemies spawning on a seeded ring around the player, steering + separation (uniform grid)
- Auto-fire rapid projectile weapon (nearest target), hit flash, knockback, XP/levels (no upgrade choice yet)
- CPU SoA particle pool with hard cap; death/impact/muzzle bursts
- Fixed 60 Hz simulation decoupled from the 60 Hz display; offscreen HDR render at a configurable resolution
- Seeded PRNG streams per subsystem; waypoint autopilot; state/event hashes; host determinism tests

## Status — Milestone 3 (Parametric Workload + Benchmark Config) ✅
- Sustained ambient particle emitter holding P0–P4 targets (0 / 2.5k / 5k / 10k / 20k), pre-warmed, own RNG stream
- Motion presets (SLOW/MEDIUM/FAST/EXTREME) as independent speed × lifetime axes
- Enemy population presets S0–S4 (10 → 1000 alive) via spawn rate/count; invulnerable-player option for runs
- `NeonBenchmarkConfig` + strict flat-JSON reader/writer + field reflection (drives the future Research UI)
- Renderer: exact render resolution, `renderRateHz`/`presentRateHz` divisor (30 Hz render → 60 Hz present works today)
- Deterministic transcendental math (`detmath.h`) and `-ffp-contract=off`: identical hashes across `-O0`/`-O2` and host↔device

## Orientation
The game is **portrait** (2026-09-01 decision). View framing is by half-width (10 world units → ~20 wide,
~43 tall on a 9:19.5 phone); arena 48×72; enemies spawn 24–28 units out (off-screen); default render
resolution 720×1280 (`renderShortSide` = 720 when a config leaves the size unset).

## NPU feasibility (Poco X6 Pro, 2026-09-01) ✅
NNAPI probe (`npu_probe.cpp`, `--ez npuProbe true`): 3.7 GMAC fp16 conv net at 720×1280 runs in **4.25 ms** on the
APU with AHardwareBuffer zero-copy + burst (26 ms via CPU buffers, 1040 ms on CPU); 11.7 GMAC int8 in 7.3 ms.
See `docs/spike-npu-poco-2026-09-01.md`. Android CSV now carries battery power/thermal columns; run energy
tests on battery (Wi‑Fi adb) — USB charging contaminates current.

## Status — Android bring-up ✅ (first hardware results 2026-09-01, Poco X6 Pro)
- `runtime/` shared C++ session/frame-log/runner, host-tested, identical CSV schema to iOS
- `android/`: Kotlin activity (immersive portrait, floating joystick, thermal/battery polling, display-mode pinning,
  device info JSON), JNI bridge, native render thread, **Vulkan renderer** (offscreen R16G16B16A16 ping-pong,
  instanced SDF quads via SSBO, tonemap blit, render/present divisor, timestamp queries), GLSL ports of the
  Metal shaders compiled to SPIR-V at build time
- Poco X6 (Dimensity 8300 / Mali-G615, Android 16): S2P2 and S2P2-r30p60 ran to completion; **event hash equals the
  host and iOS Simulator** (`85fc37ce4435c9de`) — the simulation is bit-identical across Apple and MediaTek
- HyperOS keeps the 120 Hz panel at 120 Hz regardless of app requests; the engine paces frames to `presentRateHz`
  itself, but set Settings → Display → Refresh rate → **60 Hz** on the Poco before measurement runs
- Not yet on Android: ground-truth capture (PNG/aux export), keyboard shortcuts

## Status — Milestone 8' (Aux Targets + Ground-Truth Capture) ✅
- Instances carry velocity/age/class; capture frames also write an aux target: screen-space motion vectors
  (px/frame), object age, overlap count, and front-most object class — only inside each shape's SDF core
- `captureFrames > 0` in a config → lockstep simulation (N ticks per drawn frame), tonemapped 8-bit PNG + deflated
  fp16 aux per frame, `index.csv` (frame ↔ tick ↔ camera), `capture.json` (format), bounded readback pool (no drops)
- `tools/capture_tools.py verify|split|stats` — structural check, N× interpolation splits, aux statistics and
  trivial baselines (repeat-previous / blend-neighbours PSNR)
- Verified: 300 frames at 1280×720, tick deltas exactly 1, byte-identical PNGs across two runs

## Status — Milestone 9 (Frame generation) — trained model integrated, on-device pending
- Android NNAPI slot (v1 two-frame blend, `frameGenModel: BLEND`): verified on the Poco — fg p50 ≈ 2.4–2.9 ms,
  +1.4 W that is all inference (the zero-copy hand-off is free)
- Trained sim-aware interpolator (`training/`, pilot +2.1 dB whole-frame over the engine-mv warp) exported for both
  NPUs and wired into both apps as `frameGenModel: FUSION` (`models/fg`, `tools/deploy_fg_model.sh`): iOS Core ML
  with zero-copy IOSurface tensors, verified in the Simulator against PyTorch and the ground-truth capture;
  Android NNAPI conv graph + Vulkan aux targets and compute passes, compiled — not yet run on a phone
- Configs: `bench-S2P2-r30p60-fg` (NNAPI blend), `-fgnet` (NNAPI FUSION), `-coreml` (Core ML FUSION)

## Status — Milestone 7' (Automated Benchmarking) ✅
- `BenchmarkRunner`: comma-separated job queue, warm-up/measure phases keyed to simulation ticks,
  clean reset per job, optional process exit for unattended automation
- Per-frame CSV: present interval, CPU encode, GPU time (command-buffer timestamps), rendered/re-presented,
  sim steps, long-frame flag, entity/particle counts, player position, thermal state, memory footprint
- `summary.json`: device/OS/Metal/build/core identifiers, frame-generation capabilities (Apple GPU
  family, MetalFX upscalers + frame interpolation, Neural Engine cores), percentiles (p50/p95/p99),
  true presentation interval + drop count from `MTLDrawable.presentedTime` (iOS), thermal/battery
  start–end, dropped sim time, final hashes, build provenance (git commit + dirty flag, toolchain, core
  compile facts), platform state at job start/end (charging, low-power, brightness, active refresh
  mode) and the frame-generation backend; every summary carries its measurement definitions in
  `notes`; simulator runs are flagged as non-representative. The HUD is off during Research Mode runs.
- `tools/ios_device_run.sh` / `tools/android_run.sh` (`REPEATS=N`, rotated job order, `PRIMER` job),
  `tools/pull_results.sh`, `tools/summarize.py` (one line per run), `tools/aggregate.py` (N + median
  [min–max] per test across repeats, commits kept apart, `run.json.rejected` runs skipped),
  `tools/android_idle_check.py` (background-drain gate for energy sessions)

See `docs/ARCHITECTURE.md` for design decisions and the research hooks.
