# Architecture

## Why native + a shared C++ core
The research goal (frame interpolation via Core ML / MetalFX, access to consecutive
rendered frames, controllable render/present rates, device instrumentation) is
easiest with direct Metal access. Gameplay must nevertheless run on Android, so
all simulation lives in a dependency-free C++17 library with a **C ABI**
(`core/include/neon/neon_core.h`). Swift imports it through a bridging header;
Android will consume it through the NDK (CMake + JNI). Platform code only does
input, rendering, timing and instrumentation.

```
core/  (platform-independent)              ios/ (platform)
 ┌───────────────────────────────┐          ┌──────────────────────────────┐
 │ World::step()  fixed dt       │ C ABI    │ GameSession  (accumulator)   │
 │  player · spawner · enemies   │◄────────►│ InputController (touch/kbd)  │
 │  weapon · projectiles         │          │ Renderer (Metal)             │
 │  particles · camera · events  │          │ HUDView                      │
 │ Rng streams · hashes          │          └──────────────────────────────┘
 └───────────────────────────────┘
```

## Determinism
- `Rng` is PCG32. The master seed is split into independent streams
  (`RNG_STREAM_SPAWN`, `_WEAPON`, `_PARTICLES`, `_AUTOPILOT`, `_ARENA`), so changing
  the particle workload cannot perturb enemy spawning. Stream ids are append-only.
- `emitBurst` always consumes its RNG values even when the pool is full, so a
  smaller `maxParticles` yields the same surviving particles' parameters.
- Tick order is fixed and documented in `world.h`. All pools are SoA with
  swap-remove; iteration order is index order; grid queries are ordered by cell
  then index. Ties (e.g. nearest target) break by lowest index.
- The camera is simulated inside the tick so captured frames depend only on
  `(config, input sequence, tick)`.
- `neon_world_state_hash` fingerprints everything; `neon_world_event_hash`
  fingerprints gameplay events only. `core/tests/determinism_test.cpp` asserts
  that identical runs match tick-for-tick and that particle settings leave the
  event hash unchanged.
- Floating point — three rules, all verified empirically (Milestone 3):
  1. No `-ffast-math`.
  2. `-ffp-contract=off` everywhere (Makefile, CMake, Xcode). Otherwise `-O2`
     fuses multiply-adds that `-O0` does not.
  3. The simulation never calls libm `sin/cos/exp/atan2`; it uses the pure
     float-arithmetic versions in `core/src/detmath.h` (Cephes polynomials,
     ≤3e-7 abs error). Reason found the hard way: clang at `-O1+` fuses adjacent
     `sinf/cosf` into `__sincosf_stret`, whose last bit differs from the separate
     calls, and `-fno-builtin` does not stop it because libc++'s wrappers call
     `__builtin_*` explicitly. Android's bionic libm differs from Apple's too.
     `sqrt` and `floor` are IEEE-exact and are used directly.
  Result: a `-O2` macOS host run and a `-O0` iOS Simulator run of
  `configs/bench-S2P2.json` agree bit-for-bit on state and event hashes at
  tick 3900. Run `neon_headless --hash-every 1` on two builds and `diff` to
  bisect any future divergence to the first tick.

## Simulation / render / presentation rates
`GameSession` accumulates real time and calls `neon_world_step` at
`config.fixedDeltaTime` (60 Hz). The display runs at `MTKView.preferredFramesPerSecond`.
They are independent already; `interpolationAlpha` is exposed for later render
interpolation. Frame generation will sit between `Renderer`'s offscreen pass and
the present pass (see below).

## Rendering
- One instanced draw: the core writes `NeonInstance` (48 B, packed) straight into
  a shared `MTLBuffer` (triple-buffered). The vertex shader expands a quad per
  instance, the fragment shader evaluates an SDF per shape (circle/square/
  triangle/diamond/glow/streak) with an outline + bloom falloff. No textures.
- Everything composites additively into an `rgba16Float` offscreen target at a
  configurable resolution (default height 720, width from aspect; set
  `Renderer.Settings.renderWidth` for exact 1280×720). A final pass tonemaps and
  aspect-fits it to the drawable.
- The offscreen target is double-buffered: `currentFrameTexture` /
  `previousFrameTexture` are the inputs a future `FrameInterpolator` protocol
  (None / MetalFX / CoreML) will consume before presentation.
- Grid background and arena border are procedural in the fragment shader.

## Workload control (Milestone 3)
- **Ambient emitter** (`World::stepAmbient`): keeps `particlesAmbient` at
  `ambientParticleTarget` by topping up after integration each tick; pre-warmed
  at reset with randomised ages so there is no start-up wave. Straight-line
  motion (no drag) so pre-warm can advance positions exactly and so motion is a
  clean variable for interpolation studies. Own RNG stream (`RNG_STREAM_AMBIENT`).
  Gameplay bursts still happen on top; the total and the ambient subset are both
  reported, and dropped requests are counted — nothing is hidden.
- **Presets** (`config_presets.cpp`) are data that write `NeonConfig` fields:
  P0–P4 (ambient target + pool headroom; P0 also disables bursts), motion
  SLOW/MEDIUM/FAST/EXTREME (speed × lifetime scale), S0–S4 (max alive, spawn
  interval, spawn count). Explicit JSON fields override presets.
- **`NeonBenchmarkConfig` + JSON** (`config_json.cpp`): one flat object, strict
  (unknown keys are errors), enums by name, `u64` seeds parsed exactly, stable
  round trip. The same field table exposes reflection (`neon_field_*`) so the
  Research UI can be generated rather than hand-written.
- **Presentation vs rendering** (`Renderer.Presentation`): `presentRateHz /
  renderRateHz` gives a divisor; the scene pass runs on every N-th draw and the
  last rendered texture is re-presented in between. `renderedFrames /
  presentedFrames` is shown in the HUD. This is the exact slot where a frame
  generator will replace "re-present" with "synthesise".
- **Run completion**: `GameSession` freezes at `(warmup + duration) / dt` ticks
  and records the hashes; exporting is the runner's job.

## Benchmark runner & logging (Milestone 7')
- `BenchmarkRunner` (`ios/NeonSwarm/Research/`) owns a job queue built from
  `-benchmark a,b,c`. Per job: apply resolution/rates → new `GameSession` →
  record one `FrameRecord` per draw → when the session freezes, compute the
  summary, wait 250 ms for in-flight GPU timestamps, write files, start the next
  job. `-exitWhenDone 1` terminates the process for scripted runs.
- Phase boundaries are **simulation ticks**, not wall time, so warm-up and
  measure windows contain identical simulated content across devices.
- Benchmark jobs run in **lockstep** (since 2026-09-09): each draw advances
  exactly `presentRate / simRate` ticks, so frame k shows the same content on
  every device and run. Wall-clock stepping (Game Mode only now) made the
  ticks-per-frame depend on frame jitter — 22 % irregular frames in the first
  Poco frame-generation run versus under 1 % in its control — which confounded
  every FG-versus-control comparison. Pacing is measured independently
  (`present_interval_ms`, `presented_interval_ms`); a stalled frame delays the
  simulation rather than dropping ticks.
- Energy runs measure **whole-device** power at the battery terminals, so anything
  else the phone is doing lands in the number. `ENERGY=1` therefore refuses to
  start while charging, and first runs `tools/android_idle_check.py`: battery
  accounting is reset, the phone idles with the benchmark stopped, and per-app
  drain must be below a threshold for every app that is not the benchmark, the
  launcher or a platform UID. Each run directory keeps the idle baseline and the
  session's per-UID drain, so a contaminated session is detectable afterwards.
  This exists because another app's backup once added ~1 W to every variant of
  a session (2026-09-15) and was only noticed because the fixed-workload PRIMER
  job varied by 0.8 W between repeats.
- Repeats: the run scripts launch a suite `REPEATS` times as separate
  processes with the job order rotated per repeat and a throw-away `PRIMER`
  job first (the first job of a process lands in the late-callback regime on
  iOS); `tools/aggregate.py` reports N and median [min–max] per test and keeps
  samples from different commits or dirty trees visibly apart.
- GPU time comes from `MTLCommandBuffer.gpuStartTime/gpuEndTime`, attributed to
  its frame id via the completion handler; it covers both passes (scene + blit).
  CPU encode time is the CPU span that builds and commits the frame's command
  buffer: it starts after the in-flight semaphore wait and excludes
  `currentDrawable` acquisition, the same span as Android's timer (which starts
  after `vkWaitForFences` / `vkAcquireNextImageKHR`). Both waits block for most
  of a frame on hardware when the CPU runs ahead of the display, so including
  them (as iOS did before 2026-09-08) reports ~16 ms of "encode" on a phone.
  Present interval is the delta between draw-callback starts, not presentation
  timestamps; `long_frame` flags intervals > 1.5× the expected period.
  `presented_interval_ms` (iOS, since 2026-09-08) is the delta between
  `MTLDrawable.presentedTime` of consecutive presented frames — the true
  presentation interval, reported by the drawable's presented handler — and
  `longPresentedFrames` counts those > 1.5× expected (true drops). It is empty
  on the simulator (the API is absent from that SDK) and on Android (no
  presentation timestamps). The CAMetalLayer keeps the default pool of three
  drawables: with three, a suite's first job can settle into a regime where the
  CPU runs ahead by the whole pool and every callback blocks in
  `currentDrawable` (extra latency, 13/20 ms callback jitter on a strict
  6-frame period = the HUD update cadence); `maximumDrawableCount = 2` was
  tried to bound run-ahead and rejected — on the iPhone 12 it halved the
  presentation rate in every job (`presented_interval_ms` = exactly two refresh
  periods, `longPresentedFrames` = all), which is precisely what the new column
  is there to catch.
  Memory is `task_info` `phys_footprint`; thermal is `ProcessInfo.thermalState`;
  battery level is recorded when the platform reports one.
- Metadata (`DeviceInfo`): model identifier, OS, Metal device name, highest Apple
  GPU family, MetalFX spatial/temporal/frame-interpolation support (frame
  interpolation is an iOS 26 API; these keys are omitted where the query is
  impossible, e.g. the simulator), Neural Engine presence and core count (Core ML
  compute devices), screen, refresh cap, app version/build, Debug/Release, core
  version. All are queried facts, never estimates. The summary's `notes` state
  the measurement definitions and flag simulator runs.
- Provenance and state (both runtimes, since 2026-09-09): `build` (git sha,
  branch, dirty flag, build time, toolchain, and the core library's own
  compile-time report: compiler, optimised, fast-math, NDEBUG, and an FMA
  canary that detects a violated `-ffp-contract=off`), `stateStart`/`stateEnd`
  (battery state, Low Power / battery saver, brightness, active refresh mode,
  thermal state at job start and end), `frameGenBackend` (NNAPI accelerator
  facts on Android, null on iOS) and `hudEnabled`. The HUD is off in Research
  Mode: it is UI work inside the measured frame loop. The run scripts add a
  host-side `run.json` (launch arguments, transport, tools commit, host) to
  every pulled run.
- Interruptions and one device schema (both runtimes, since 2026-09-21):
  `interruptions` lists platform events that hit the job — `{kind, wallS, phase}`
  with kinds `inactive`/`active` (app lost/regained focus), `background`,
  `memoryWarning`, `batteryStateChanged`, `lowPowerModeChanged`, plus Android's
  `surfaceLost`/`surfaceBound`. An empty list is a clean job; `tools/aggregate.py`
  drops a job with a measure-phase entry, `tools/summarize.py` shows the count
  (`intr`, `!` = measure phase). The `device` block has the same 34 keys on
  both platforms: what a platform cannot answer is `null` (Apple GPU family /
  MetalFX / Neural Engine on Android; SoC, Vulkan device, NNAPI devices on
  iOS). `nnapiDevices` (name, type, version, feature level — enumeration only)
  and `nnapiAcceleratorAvailable` are Android's analogue of the Neural Engine
  facts; what a job actually used stays in `frameGenBackend`.
- Sanity check from the first suite: `S2P2-r30p60` reports the same event hash
  as `S2P2` (`379c4859a1cdb8f6`) — the render/present divisor is invisible to
  the simulation, as required.

## Ground-truth capture & auxiliary targets (Milestone 8')
- `NeonInstance` (64 B) carries `vx, vy` (the velocity applied this tick, so
  `pos - v*dt` is the previous position for linear movers — tested), `age`,
  `objectClass` and (2026-09-21) `remaining`: seconds until lifetime expiry — exact for
  particles (tested: it predicts the next tick's despawns), an upper bound for projectiles
  (a hit ends them earlier), `NEON_REMAINING_UNKNOWN` (-1) for enemies and the player.
- Capture frames render with MRT: attachment 0 HDR colour (additive), attachment 1
  `rgba16Float` = (motion x, motion y in px/frame image space, age s, overlap count),
  attachment 2 `rg16Float` = (object class, remaining lifetime s) — capture `format_version` 2.
  **Spawn/despawn masks** follow per frame window: born = `age < frame_dt`, gone in the next
  window = `0 < remaining <= frame_dt`. Enemy deaths are gameplay events: an extrapolator cannot
  know them, an interpolator's ground truth reads them from the next frame's class plane — the
  paper must state this asymmetry. Attachments 1–2 use source-alpha
  blending with alpha = SDF-core coverage (1 inside, 0 in the glow halo), so
  the front-most object overwrites and halos never pollute masks; alpha
  accumulates overlap count. This needs no programmable blending, so the Vulkan
  port can do the same.
- Motion vectors are first-order: `(vel * frameDt - cameraDelta)` projected to
  pixels, where `frameDt` and `cameraDelta` are measured between *rendered*
  frames (so they are correct for 30 Hz render / 60 Hz present).
- **Lockstep**: when `captureFrames > 0`, `GameSession` advances exactly
  `simRate / presentRate` ticks per drawn frame; wall time is ignored. Frame k
  in `index.csv` is tick `warmupTicks + k * ticksPerDrawnFrame`. Timing from
  such runs is flagged non-representative in `summary.json`.
- Export path: scene(+aux) → tonemap into an LDR texture (exactly what is
  presented) → present pass-through → blit colour/aux into a 3-slot pool of
  shared buffers → completion handler hands the slot to a serial writer
  (PNG via ImageIO, aux as raw-deflate fp16). The frame loop blocks when the
  pool is exhausted, so no frame is ever skipped.
- Offline: `tools/capture_tools.py` verifies structure, produces N× split lists
  (inputs F(t-1), F(t+1) → target F(t)), and reports aux statistics plus
  repeat/blend PSNR baselines. Determinism check: two capture runs of the same
  config produce byte-identical PNGs.

## Cross-platform runtime and Android
- `runtime/` holds the platform-independent half of what the Swift app does:
  `GameSession` (accumulator / lockstep), `FrameLog` (CSV, same header string as
  `FrameLog.swift` — asserted by `runtime/tests/runtime_test.cpp`),
  `BenchmarkRunner` (job queue, tick-based phases, summary JSON with the same
  keys and percentile rule — empty series are `null` on both platforms; the
  `device` block is the one platform-specific part: Apple-only keys such as
  `metalDevice` are mirrored as `null` on Android, and the iOS capability keys
  still need their NNAPI analogue there). Platform facts arrive through `PlatformHooks`
  (clock, thermal, memory, battery, device-info JSON, results root). iOS still
  uses its Swift twin; migrating it to `runtime/` is an option once Android is
  proven, so there is exactly one runner.
- Android (`android/app/src/main/cpp`): `Engine` runs a render thread that
  binds the `ANativeWindow`, steps the session, renders, and feeds the runner;
  Kotlin only supplies surface, touch, thermal (`PowerManager.currentThermalStatus`,
  0–6 scale — not the iOS 0–3 scale; the summary records which platform), battery
  and device info. `VkRenderer` mirrors the Metal renderer: same passes, same
  blend modes, same push-constant layouts as `ShaderTypes.h`; instances are
  read from an SSBO as raw 32-bit words so the 64-byte `NeonInstance` layout is
  shared bit-for-bit (std430 would realign vec2/vec3). GPU time is a timestamp
  query pair per command buffer (period from device limits). FIFO present +
  `ANativeWindow_setFrameRate` pace presentation at the configured rate.
- Vulkan's y-down NDC is handled in the vertex shaders (`-clip.y`, and the grid
  world reconstruction), so the world appears identical to iOS.

## Frame generation (Android NNAPI backend — Milestone 9, v1)
- `frameGenMode` (`NONE`/`METALFX`/`COREML`/`NNAPI`) is a `NeonBenchmarkConfig`
  field; `NNAPI` engages `FrameInterpolator` on Android when the render/present
  divisor is ≥2 (e.g. `renderRateHz 30`, `presentRateHz 60`).
- Slot semantics (`vk_renderer.cpp`): on a render slot the scene is drawn and the
  fresh frame is copied into an NPU input buffer; the NPU blends the previous and
  current rendered frames and the **generated** image is presented; the real
  current frame is presented on the following (in-between) slot. Temporal order is
  preserved at the cost of one present period of latency — the same structure
  MetalFX frame interpolation uses. With `frameGenMode NONE` the in-between slot
  re-presents the last rendered frame, unchanged.
- Zero-copy hand-off (mandatory per the spike): the two source frames and the
  output live in `AHardwareBuffer` BLOBs wrapped both as `ANeuralNetworksMemory`
  and as imported `VkBuffer`s (`VK_ANDROID_external_memory_android_hardware_buffer`
  + `VK_EXT_queue_family_foreign`). The renderer copies image↔buffer with queue-
  family ownership transfers to/from `VK_QUEUE_FAMILY_FOREIGN_EXT`; no CPU round
  trip. If the device lacks the extensions, FG stays off and `fgStatus()` says so.
- The v1 model is a trivial two-frame blend `(a+b)*0.5` in fp16 NHWC `[1,H,W,4]`
  (ADD then MUL), compiled with `createForDevices` on a single ACCELERATOR (no CPU
  fallback), preferring the MediaTek `neuron` front-end. It exists to validate the
  pipeline and the latency column, not for quality; a learned interpolator drops
  into the same slot.
- New measured columns (shared schema): `generated` (1 = presented image was
  synthesised) and `fg_ms` (NPU inference wall time). Summary gains
  `generatedFrames` and `fgMs` stats (iOS fills them since the Core ML backend, 2026-09-30).
- First device result (Poco X6 Pro, `S2P2-r30p60-fg`, 720×1280): event hash
  `85fc37ce4435c9de` — identical to the non-FG run, i.e. generation is invisible
  to the simulation; 1801 generated / 1801 rendered frames, 0 long frames, steady
  60 Hz present, `fg_ms` p50 ≈ 2.9 ms (well within the 16.7 ms budget).
- v1 runs the fgFence wait + NPU inference synchronously on the render thread;
  steady-state still holds 60 Hz because the work fits the two-frame budget, but
  overlapping the NPU with the next frame's GPU work is a clear later optimisation
  (done as `frameGenPipeline: ASYNC`, 2026-10-04 — see the FUSION section).

## Frame generation — the trained interpolator (FUSION, both platforms, 2026-09-30)
- `frameGenModel` (`BLEND`/`FUSION`, default `BLEND`) picks what the generator runs; `frameGenMode` still picks the
  backend (`NNAPI` on Android, `COREML` on iOS — which only supports `FUSION`). `BLEND` is the v1 average above,
  unchanged, so older configs and energy results keep their meaning.
- The model (`training/nsfg`) is split the way the phones need it: warps + recombination on the GPU, the
  convolution-only fusion core on the NPU. `nsfg.export` writes the core as Core ML (`fusion_core.mlpackage`) and as
  an NNAPI layer manifest + fp16 weights (`fusion_core.json/.bin`), plus the **input contract** (`contract` in
  the json): input groups `f0, f1, w0, w1, m0, m1`, plane names, born window, motion-vector units, warp and output
  convention. `tools/deploy_fg_model.sh <run>` copies an export to `models/fg/`, which both apps bundle.
- Per rendered frame (both apps): the scene pass writes the aux targets of the capture pipeline (motion px,
  age, class, remaining lifetime; source-alpha blend so the front-most core wins) with **motion vectors per
  simulation tick** — the unit the model was trained on — i.e. `frameDt` = one tick and the camera delta over the
  last tick (tracked on every draw), whatever the render rate. A prep pass writes the frame exactly as presented
  (tonemapped, 8-bit) and the planes of `nsfg/data.py planes()`: mv (background filled from the camera delta) as
  half2, the binary born/dying/particle/solid as bits 0–3 of the frame's alpha byte, and youth/doom as half2 only
  when the contract reads them (or a verification dump is armed).
- **Plane layout (2026-10-03).** Until `b7b6da4` the planes were eight fp16 per pixel (16 B) and pack/compose read
  them whole — 2 × 14.7 MB per generated frame at 720p even for compose, which only needs mv. Pack's warp already
  loads the four ldr words of each tap, so the bits come for free: pack reads ≈ 15 instead of ≈ 37 MB, compose
  ≈ 7 instead of ≈ 30 MB of planes, prep writes 11 MB less. iOS `fgPack` also runs on a (cells, core rows, dx) grid so
  a SIMD group's stores of one channel are one contiguous run of the CRD plane row. Output bit-identical: the
  binary planes are exactly 0/1 either way and the arithmetic order is unchanged — checked with
  `tools/fg_pack_bench.sh` (the old passes frozen as `fgPrepRef/fgPackRef/fgComposeRef`; synthetic frames, pilot
  and six-plane contracts, f = 1/2, 720p and native) and with Simulator dumps of the old and new build (x, y,
  generated frames and the rebuilt planes byte-identical). M5 GPU, prep+pack+compose per generated frame: 720p
  1.42 → 0.98 ms (−31 %), half-resolution core 1.07 → 0.58 (−46 %), native 4.67 → 3.36 (−28 %); phones pending.
  Dumps keep the old `p*.f16` layout (rebuilt on the CPU), so `nsfg.verify_runtime` is unchanged.
- On a render slot with a prepared previous frame: pack (warp both frames and their planes to the middle tick with
  bilinear/border sampling = `grid_sample(align_corners=False)`; channel order from the contract) → wait → NPU →
  compose `clamp(sigmoid(m)*w0 + (1-sigmoid(m))*w1 + residual, 0, 1)` → present; the real frame follows on the next
  slot (the v1 slot structure). A new job never pairs frames across jobs.
- **Pipelines (config `frameGenPipeline`, 2026-10-04).** `SERIAL` (default — every older config) is the structure
  above: the render slot does scene → prep → pack → wait → NPU → compose → present of gen(k-1, k), so all of it must
  fit ONE present period (the iPhone 12 / Poco "late" intervals). `ASYNC` (NNAPI and COREML, BLEND and FUSION,
  render:present 1:2 only; anything else runs SERIAL and `frameGenBackend.pipeline` says so) moves the generated
  frame one slot later: the render slot first presents the real frame k-1 (its own command buffer / submit, so it
  reaches the display before the scene work), then scene k + prep + pack(k-1, k); the NPU starts when that GPU work
  completes and the in-between slot composes and presents gen(k-1, k); the next render slot presents k. Screen order
  is unchanged (k-1, gen, k, gen, …) at one more present period of latency (the real frame now shows two periods
  after it was rendered). What changes is the deadline: the NPU has from the end of pack until the in-between slot's
  compose — up to ~one present period more than SERIAL, which is what LOW_POWER's 10 ms inference (Poco) needs.
  iOS: `FrameGenerator.predictAfter` runs Core ML on a background queue from the pack command buffer's completion
  handler, the in-between draw blocks in `waitPrediction` (`frameGenBackend.asyncWaitMs` = that wait). Android: the
  render thread queues the real frame's present, then submits scene + NPU input, waits for it and runs NNAPI in the
  same `render()` call; the next `render()` composes (`frameGenBackend.asyncBlockMs` = that render-slot wait). Rows:
  the render draw is `rendered=1, generated=0` (its `gpu_ms` = real present + scene + prep + pack), the in-between
  draw `rendered=0, generated=1` (compose + present, `fg_ms`); compare pipelines on GPU per rendered frame
  (`tools/summarize.py` `gpu/rf`), not per row. `-fgProfile` / `--ez fgProfile true` rows: `presentReal`, `scene`,
  `prep`, `pack` (render slot) and `compose`, `present` (in-between slot), no `total`. Simulator check
  (2026-10-04): dumps of ASYNC and SERIAL byte-identical at every stage (x, y, planes, generated frames). Android:
  compiled, not yet run on a phone — check it first with the validation layer (`VK_VALIDATION=1 tools/android_run.sh`,
  `tools/fetch_vk_validation.sh`; messages in logcat as "VVL").
  **`ASYNC2` (2026-10-13, plan 6(e) "deeper pipelining"; configs `…-async2`):** one more present period for the NPU. The
  render slot presents the PREVIOUS pair's generated frame first (its own command buffer / submit), then scene k + prep +
  pack(k-1, k) and hands the pair to the NPU without waiting; the in-between slot presents the real frame k-1 first, then
  waits for the pack (Android: the fence; iOS: the Core ML prediction started from the pack buffer's completion handler),
  runs/collects the NPU result and composes gen(k-1, k) into the generator's output, which the next render slot presents.
  Screen order unchanged (k-1, gen(k-1,k), k, …) at two more periods of latency than SERIAL (one more than ASYNC). The NPU
  + compose budget is two periods minus the render slot's GPU time, and the render thread never blocks inside the render
  slot — on the Poco the ASYNC render slot blocked 23 ms at E3 (scene 7 + prep 0.8 + pack 8.3 + NPU 5.7), over one 16.7 ms
  period, hence its 340–368 late frames. Rows: render slot `rendered=1, generated=1` (`fg_ms` = the shown frame's NPU
  time; `gpu_ms` = gen present + scene + prep + pack), in-between `rendered=0, generated=0` (real present + compose);
  `gpu/rf` still sums a pair. `-fgProfile` rows: `present` (gen), `scene`, `prep`, `pack` / `presentReal`, `compose`.
  Android keeps a single x/y (the NPU of pair k must finish before pack k+1 — it does by construction, since the
  in-between slot waits for it) and two prep slots (compose of (k-1, k) precedes prep k+1 in queue order); no third
  slot or double-buffered tensors were needed for this schedule. Not yet run on a phone (no device tonight) — first
  run on the Poco: `S2P2-E3-r30p60-fgnet-async2` ×1 vs `-async`, byte-identity through the FGV dump, validation layer.
  iOS: the same schedule in Renderer.draw (`async2Pack` / `between2`); Simulator dumps checked byte-identical to SERIAL
  and ASYNC (2026-10-13, see the measurement log).
- **Android:** `fg_prep`/`fg_pack`/`fg_compose` compute shaders (`fg_common.glsl`), MRT pipelines
  `instances_aux`/`grid_aux` (need `independentBlend`). `fg_pack` writes the NPU input **already space-to-depth
  (CRD order)** into the AHardwareBuffer and `fg_compose` reads the output the same way: NNAPI's SPACE_TO_DEPTH /
  DEPTH_TO_SPACE are DCR-ordered and would scramble the exported weights, so the NNAPI graph is the manifest's
  CONV_2D (+ ADD for residuals) only, compiled for one accelerator with every op supported (no CPU fallback).
  `runtime/src/fusion_core.cpp` parses the manifest (host test against the export's numpy replay).
- **iOS:** `FrameGenerator.swift` + `FrameGen.metal` (twin of the Vulkan passes, same arithmetic order). Core ML
  input `x [1, cin·16, H/4, W/4]` and output `y [1, 64, H/4, W/4]` are IOSurface-backed `OneComponent16Half` pixel
  buffers wrapped as `MLMultiArray(pixelBuffer:)` (rows padded as the Neural Engine wants) and seen by Metal as
  no-copy buffers; the output backing is set so Core ML writes in place (both fall back to a copy, and
  `frameGenBackend` says which). Since 2026-10-02 the Core ML export is the convolutions only and `fgPack` /
  `fgCompose` do space-to-depth in CRD order, as on Android: inside the model `pixel_unshuffle`/`pixel_shuffle`
  were a third of its Neural Engine time (M5: 2.48 → 1.63 ms). The block is read off the model's input shape, so an
  older `[1, cin, H, W]` export still runs (`frameGenBackend.tensorLayout`/`block`).
  Compute units default to `cpuAndNeuralEngine`; `MLComputePlan` (iOS 17.4+) reports the preferred device per op.
  Pushed `Documents/models/fusion_core.mlmodelc` + `.json` win over the bundle.
- Columns: `generated`, `fg_ms` (Core ML prediction / NNAPI compute wall time); `gpu_ms` sums the frame's two
  command buffers (the prep/pack/compose passes are GPU work), `cpu_encode_ms` excludes the waits, as for v1.
  iOS `-fgProfile 1` (diagnostic) puts each pass of a generated frame in its own command buffer and reports
  per-pass GPU spans (scene+aux, prep, pack, compose, present) in `frameGenBackend.gpuProfileMs`.
- Verification: `-fgDumpFrom/-fgDumpCount` (iOS launch arguments) or `--ei fgDumpFrom/--ei fgDumpCount` (Android
  intent extras) dump the inputs, planes, NPU tensors and output of a few generated frames into `<job>/fgdump`
  (Android via a host-visible staging buffer filled inside the frame's own command buffers; x/y in NNAPI's NHWC
  space-to-depth layout; iOS NCHW space-to-depth with padded rows, `xLayout` in `meta.json`); `python -m nsfg.verify_runtime` checks every stage against PyTorch and, given a capture
  of the same config, against the real frames (2026-09-30 Simulator: frames byte-identical to the capture,
  generated frames equal to the offline model within 61.8 dB PSNR).
- Not yet: forward-warp (splat) inputs (the round-2 `--fwd-warp` variants need a scatter pass; the apps refuse such
  a contract).
- **Cost knobs (2026-10-02).** Training takes `--width/--depth/--scale/--fuse-down` (`FusionNet.from_args` rebuilds
  any run). `fuse_down` f > 1 runs the NPU core at 1/f resolution: `fgPack` (both platforms) averages f² full-
  resolution input pixels per core pixel (avg_pool2d order), `fgCompose` upsamples the mask/residual exactly like
  `interpolate(bilinear, align_corners=False)`; the contract carries `fuse_down` and the manifest's shapes are the
  core's. Verified end to end in the Simulator with an untrained f = 2 model (pack 2.6e-4, compose 2e-3, runtime vs
  offline 59.9 dB). **Latency sweep:** `nsfg.cost_sweep` exports random-weight candidate cores (Core ML + NNAPI
  manifests, 720×1280 and 1168×2528); `tools/ios_fg_sweep.sh` (`-fgLatencySweep 1`, `FgLatencySweep.swift`) and
  `tools/android_fg_sweep.sh` (`--ez fgLatencySweep true`, `fg_sweep.cpp`) time each on the phone's NPU with the
  app's own zero-copy tensors before the suite → `<run>/fg_sweep.json` (incl. the per-op device on iOS: some
  shapes are rejected by the ANE compiler and fall back to the CPU — width 32 at a 160×90 core grid, on the M5 and
  the A14 alike). iPhone 12 (2026-10-02): the Neural Engine time follows the input tensor size, not GMAC (full-
  resolution cores 5.9–6.8 ms whatever their width/depth; half-resolution cores 1.4–2.3 ms).
  The launch argument pauses the view and runs the sweep on a background queue; a placeholder Game Mode session
  exists meanwhile (viewDidLoad reads `session` — without it the app trapped at launch, fixed in `4338e43`).
- **Per-resolution models:** `nsfg.export --w W --h H` writes `fusion_core_<W>x<H>.*`; iOS loads the export of its
  render size first (Core ML shapes are fixed), NNAPI builds its graph for any size divisible by the block from the
  same weights.

## Frame generation — the MetalFX baseline (iOS, frameGenMode METALFX, 2026-10-02)
`MetalFXFrameGen.swift`: Apple's `MTLFXFrameInterpolator` (iOS 26) in the FUSION slot structure — on a render slot
with a previous rendered frame, gen(k-1, k) is encoded on the GPU in the same command buffer (no CPU wait). By
default it interpolates the frames as presented (each rendered frame is tonemapped into an 8-bit `ldr[slot]` texture
with the capture blit; output presented as is) — what shipped frame generation and FUSION see; `-mfxHDR 1` uses the
HDR frames instead (output tonemapped at present). Both cost the same on the iPhone 12 (2026-10-02). Inputs: the HDR frames, a motion texture `fxMotion`
builds from the aux target (object mv per tick) and the camera motion on the background, scaled by −(ticks between
rendered frames) because MetalFX wants vectors back to the previous frame; a constant depth (2D scene). History is
reset per job; MetalFX passes the current frame through for the first two calls, then interpolates (Mac check on the
iPhone 12 dump: 32.7 / 32.4 dB vs the real frames, the pilot model 33.9 / 32.6, blend 24.5). Not in the Simulator
SDK (`#if canImport(MetalFX)` stub; the app's deployment target is below iOS 26, so the interpolator is stored
type-erased behind `#available`). `fg_ms` stays empty (GPU work inside the frame's command buffer; `gpu_ms` includes
it). Since 2026-10-13 `-fgProfile 1` also records MetalFX frames (`frameGenBackend.gpuProfileMs`: `scene` = scene+aux +
bloom + the LDR tonemap, `metalfx` = motion build + interpolator, `present`, `total`) — a diagnostic launch like FUSION's
(the command-buffer split adds submits; never quote a profiled job as the timing run), and `-fgDumpFrom/-fgDumpCount`
write `gen.rgba8` + `f0/f1.rgba8` + `meta.json` (backend METALFX; LDR mode only) into `<job>/fgdump/gen-<tick>/`, which
`python -m nsfg.verify_runtime --capture …` scores as PSNR vs the real frame next to the offline FusionNet and the blend.
iPhone 12: ~34 ms of GPU per generated pair at 720p (≈ 11 % of 60 Hz
intervals late), ~62 ms at 1168×2528 — see the measurement log of 2026-10-02.

## Render-cost effects — heavy scenes (2026-10-02)
`SceneEffects.swift` / Shaders.metal (Android: the Vulkan twin): `bloomLevels` = dual-filter bloom (bright pass with
soft knee, `bloomLevels` downsamples, additive upsamples, composited into the HDR frame after the scene pass — FG,
presentation and capture see the bloomed image); `lightCount` = the first N render instances as point lights,
splatted additively into a full-resolution light buffer before the scene pass and read by the grid shader (lines
reflect more than tiles). Only on frames that render a scene; aux targets and the simulation are untouched. Presets
`effectsPreset` E0–E4 (E4 added 2026-10-13: 6 bloom levels + 2048 lights of radius 20, the step past E3 that native
60 Hz still survived at native resolution; unmeasured on phones yet); `renderNative` renders at the display's pixels (multiple of 16). They exist to make native
rendering cost what a shipped game's does, so frame generation can be judged where it would be used.

## Data-driven content
- Enemy archetypes: `EnemyTypeDef` table in `entities.h` (speed, hp, radius,
  damage, xp, shape, colour, spawn weight). Milestone 4 adds rows, not classes.
- Weapon/particle/player tunables: `NeonConfig` (POD, serialisable → benchmark configs).

## Performance notes (Milestone 1)
- No heap allocation during `step()`; pools sized at reset.
- Enemy separation and projectile hits use a uniform grid rebuilt per tick
  (counting sort, no allocations).
- Host measurement, 60 Hz, ~20 s in: ≈0.002 ms per tick with tens of enemies.
  Device measurements are the per-frame `frames.csv` columns and `summary.json`
  percentiles (definitions above and in each summary's `notes`); the HUD shows
  the same `cpu_encode_ms` span and an EMA of draw-callback intervals as FPS.
  Nothing is estimated.

## Known limitations / TODO
- Frame generation FUSION: forward-warp model inputs not implemented. SERIAL (default) runs the GPU wait + NPU
  inside the render slot (like v1); ASYNC overlaps it with the slot boundary but still waits on the render thread
  (Android) / in the in-between draw (iOS); ASYNC ran on the Tab and the Poco (byte-identical to SERIAL, 2026-10-05).
  ASYNC2 (deeper pipelining, 2026-10-13) ran on the iPhone 12; on Android it is compiled, not yet run on a phone.
- Android: capture (PNG/aux export) is not implemented. (The swapchain pre-rotates
  since 2026-10-05, `cc95413`; before that the compositor rotated frames on the Tab.)
- Piercing projectiles can re-hit the same enemy on consecutive ticks (pierce is 0 today).
- Level-ups are counted but there is no upgrade choice yet.
- Enemy–player contact uses the enemy loop, not the grid (fine at current counts).
- Render interpolation between ticks is not applied yet (alpha is exposed).
- Motion vectors are first-order over the frame window; objects that change
  velocity inside a multi-tick window (knockback, separation) are approximate.
  Exact per-object previous positions can be added if a learned model needs them.
- Capture uses PNG (8-bit) for colour; an HDR (fp16) colour export can be added
  for training if tonemapping proves to matter.
- No per-frame power measurement on iOS; energy will come from Instruments'
  Power Profiler / MetricKit correlated by timestamp (to be evaluated on the
  iPhone 12).
- Preset numbers are the brief's starting targets, not device-calibrated.
- No audio, no bloom post-process (SDF glow only), no persistence.
