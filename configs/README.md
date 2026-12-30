# Benchmark configurations

One flat JSON object per run. Keys are `NeonBenchmarkConfig` fields plus every
`NeonConfig` field (see `core/include/neon/neon_core.h`). Unknown keys are
rejected. Preset keys (`enemyPreset` S0–S4, `particlePreset` P0–P4,
`motionPreset` SLOW/MEDIUM/FAST/EXTREME) are applied first; any explicit field
overrides them.

Naming: `bench-<enemy><particle>[-<motion>][-r<render>p<present>][-fg]`; `bench-capture-*` runs
export ground-truth frames (`captureFrames` > 0 → lockstep, timing not representative).
`-fg` sets `frameGenMode: "NNAPI"`: on Android the in-between present slot is an
NPU-synthesised frame instead of a re-present (needs `renderRateHz` < `presentRateHz`
and a device with AHardwareBuffer↔Vulkan import; falls back to re-present otherwise).
`frames.csv` marks these rows `generated=1` with the inference time in `fg_ms`.
`frameGenModel` picks what the generator runs: `BLEND` (default, the v1 two-frame average) or `FUSION` (the
trained interpolator in `models/fg`, see `training/README.md`). `bench-S2P2-r30p60-fgnet` = NNAPI + FUSION
(Android), `bench-S2P2-r30p60-coreml` = COREML + FUSION (iOS; the only model Core ML runs). Their control is
`bench-S2P2-r30p60`, the v1 comparison `bench-S2P2-r30p60-fg`. `bench-FGV-S2P2-MEDIUM-{coreml,fgnet}` are
**verification** jobs, not benchmarks: the pilot-v0 test window `CAP-S2P2-MEDIUM-s12345-w5` (same seed, presets,
5 s warm-up + 5 s) at 30→60 Hz with FUSION, meant for a dump (`-fgDumpFrom 400 -fgDumpCount 4` /
`--ei fgDumpFrom 400 --ei fgDumpCount 4`) checked against that capture with `nsfg.verify_runtime`.
`bench-FGV-S2P2-MEDIUM-metalfx` (2026-10-15) is the same window with `frameGenMode: "METALFX"` (iOS only, no
`frameGenModel`): its dump gives the MetalFX PSNR row next to FusionNet/blend (`verify_runtime` METALFX mode).
`frameGenPipeline` (2026-10-04): `SERIAL` (default, every older config) composes and presents the generated frame
in the render slot; `ASYNC` presents the previous real frame in the render slot and the generated one in the
in-between slot, so the NPU runs across the slot boundary (render:present 1:2 only; `docs/ARCHITECTURE.md`
"Pipelines"). ASYNC twins carry the suffix `-async`: `bench-S2P2-r30p60-{coreml,fgnet,fg}-async`,
`bench-S2P2-E3-r30p60-{coreml,fgnet}-async`, `bench-S2P2-r60p120-{coreml,fgnet}-async` and the verification jobs
`bench-FGV-S2P2-MEDIUM-{coreml,fgnet}-async` (a dump must be byte-identical to the SERIAL one at the same ticks — the
rendered tick parity follows the job's position in the suite, so compare jobs at the same position).
`ASYNC2` (2026-10-13, "deeper pipelining": the generated frame is presented two slots after its pack, the real frame in
between — one more period for the NPU, one more period of latency; `docs/ARCHITECTURE.md` "Pipelines") has the same
twins with the suffix `-async2` (11 configs: `S2P2-r30p60-{coreml,fgnet,fg}`, `S2P2-E{3,4}-r30p60-{coreml,fgnet}`,
`S2P2-r60p120-{coreml,fgnet}`, `FGV-S2P2-MEDIUM-{coreml,fgnet}`).
**Heavy scenes (2026-10-02, render-cost axis for the break-even of frame generation vs native rendering):**
`effectsPreset` E0–E4 (applied first, like the other presets) sets `bloomLevels` / `lightCount` / `lightRadius`
(E0 off = every older config; E1 HDR bloom, 5 levels; E2 bloom + 256 dynamic floor lights; E3 6 levels + 1024
larger lights; **E4** v2 (2026-10-17, not yet measured) = E3 + `lightLoop` 32: the lit floor evaluates the first 32
lights at every pixel with no culling, so its ALU scales with pixels × lights where tile memory can't hide it. E4 v1
(2048 lights of radius 20) added nothing at native on the iPhone 12 or the Poco (`docs/e4-redesign-plan.md`).
Calibrate with `bench-S2P2-native-E4-k{16,64,128}` (explicit `lightLoop`; target native 18–22 ms) and revise E4's
number in `core/src/config_presets.cpp`); `bloomIntensity`, `bloomThreshold`, `lightIntensity`, `lightLoop`
fine-tune them. `renderNative: 1` renders
at the display's native pixels rounded down to a multiple of 16 (iPhone 12 1168×2528, iPhone 17 Pro Max
1312×2864) instead of `renderWidth/Height`. All renderer-only: the event hash stays `85fc37ce4435c9de`.
Matrix: `bench-S2P2-E{1,2,3,4}` (native 60) with `-r30p60-coreml` (iOS FUSION), `-r30p60-fgnet` (Android FUSION),
`-r30p60-metalfx` (iOS vendor baseline, `frameGenMode: "METALFX"`); the same at native resolution as
`bench-S2P2-native-E{0..4}[-r30p60-{coreml,fgnet,metalfx}]` (E4's 18 configs are the E3 set's twins, incl. the
`-async` ones). FUSION at native resolution needs the per-size
export on iOS (`nsfg.export --w 1168 --h 2528` → `fusion_core_1168x2528.*`, deployed with the rest); NNAPI
builds its graph for any size. `bench-S2P2-r30p60-metalfx` is the E0/720p MetalFX job.

`bench-S2P2-r120p120` is a **120 Hz pacing probe, not a native-120 content control**. The simulation
steps at a fixed 1/60 s and lockstep advances `max(1, round(60/presentRateHz))` = 1 tick per draw, so every
frame is exactly an `S2P2` frame (same `event_hash`) and the game plays at 2× wall-clock speed (3900 frames in
32.5 s). It measures whether a ProMotion device holds 120 Hz and the per-frame CPU/GPU cost at that pace; a
true native-120 reference needs a 120 Hz simulation step. Needs `CADisableMinimumFrameDurationOnPhone` (set in
the Xcode project) on iPhone, else iOS caps the app at 60 fps. Run it as its own suite: suites share one
`presentRateHz` on Android.

**60→120 Hz (2026-10-03, ProMotion: iPhone 17 Pro Max, Tab S7+, Poco at 120):** the same lockstep, so
`renderRateHz 60` / `presentRateHz 120` is the 30→60 structure at twice the pace — rendered frames every second
tick, the generated frame is the middle tick, same `event_hash`, 2× game speed. Native 120 control
`bench-S2P2[-E{1,2,3,4}]-r120p120` / `bench-S2P2-native-E{0..4}-r120p120`; re-present control `bench-S2P2-r60p120`;
frame generation `…-r60p120-{coreml,metalfx,fgnet}` at 720p (E0–E4) and native resolution (E0–E4; iOS FUSION there
needs `fusion_core_1312x2864` on the 17 Pro Max). Break-even question: native 120 must render in ≤ 8.3 ms, frame
generation must fit a rendered + a generated frame in 16.7 ms. Keep 120 Hz jobs in their own suite (Android pins
the display mode from the first job).

**§5.3 render-cost sweep (2026-10-18, the author's design: `lightLoop` k as the cost axis, at 720p):**
`bench-S2P2-E4-k{64,128,256,512}` (native 60) with `-r30p60-coreml` (iOS FUSION) and `-r30p60-fgnet` (Android
FUSION); `S2P2-E3` / `S2P2-E3-r30p60-{coreml,fgnet}` are the k = 0 points. The break-even is the k where native 60
fails and 30 → 60 still holds. Added 2026-10-19 after the first SERIAL sweep (FG late before native on the Poco and
KS): `-r30p60-{coreml,fgnet}-{async,async2}` (the design's "ASYNC where SERIAL is late") and `-r30p60-{coreml,fgnet}-n30`
(`modeSchedule "0:N30"`: same job with FG loaded but paused, so native 30 Hz at that k — the cadence control).

**§7 schedules (2026-10-18, the study text (s7, not released)):** `modeSchedule` and `lightLoopSchedule` are strings
`"<seconds>:<value>,…"` (ascending, the first at 0), piecewise constant over the job's simulation time (warm-up
included; lockstep, so the same content gets the same step on every device), restarting every
`scheduleRepeatSeconds` (0 = the last value holds). Modes: `FG` = the job's frame generation, `N60` = render every
present slot, `N30` = render at `renderRateHz` and re-present; in N60/N30 the model stays loaded and idle, so a switch
costs what a game would pay. `modeSchedule` needs FUSION and present ≥ 2 × render. frames.csv gains `mode` and
`light_loop` columns (both platforms). Configs: `bench-S2P2-E4-sched[-r30p60-{fgnet,coreml}-{async,async2}]` = 25-min
fixed-mode sessions with k cycling 0 → 64 → 128 → 256 → 512 every 60 s (5-min cycle) — after the §5.3 sweep this is the
iPhone cycle (the A14's native edge lies between 256 and 512, the A19 Pro holds 60 Hz at 512);
`bench-S2P2-E4-sched256[-r30p60-fgnet-{async,async2}]` (2026-10-22) = the same sessions with the POCO cycle
0 → 64 → 128 → 192 → 256 (Table 4c: its native and ASYNC2 edges both lie between 128 and 256, and at 512 every mode
runs at 0.35–0.40 of real time, so a 512 step teaches the policy nothing); the cycle is per device, read from its sweep; `bench-S2P2-E4-k128-switch-r30p60-{fgnet,coreml}-async` = FG ↔ N60 every 10 s for 5 min (switch cost).
LOW_POWER sessions: the same configs with `FG_PREFERENCE=lowpower`. Replay: `tools/policy_replay.py`.

Run on the host (no rendering):
```sh
core/build/neon_headless --config configs/bench-S2P2.json
core/build/neon_headless --print-config          # dump every field with defaults
```
Run in the iOS app: pass `-benchmark S2P2` (file stem without `bench-`) as a
launch argument, e.g. `xcrun simctl launch "iPhone 17" com.neonswarm.research -benchmark S2P2`.
The app and the host runner must report the same `event_hash` for a config.

Suites (`-benchmark a,b,c`): every job in one suite must use the same `presentRateHz`, because
the Android display mode is pinned once at launch from the first job.
`bench-PRIMER.json` is the 15 s throw-away job the run scripts prepend to every launch
(`PRIMER=1`, default) so no measured job is the first job of a process; `tools/aggregate.py` skips it.
All benchmark jobs advance the simulation in lockstep (exact ticks per draw); see docs/ARCHITECTURE.md.
