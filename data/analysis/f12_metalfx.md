# F12 data: MetalFX launches on the iPhone 12 (A14) and the A19 Pro ratio

Script: `tools/f12_metalfx_launches.py` (std-lib; imports `analyse()` and `pct()` from `tools/ks_reanalysis.py`;
gpu/rf as `tools/summarize.py`). Run 2026-12-01 on the stored files, no device. Folder root:
`results/ios/NeonSwarmResults/`.

Definitions: late = measure-phase rows with `presented_interval_ms` > 1.5 periods (25 ms at 60 Hz), the iOS rule of
`ks_reanalysis.analyse()`; n = rows with a presented timestamp. Sim speed = `analyse()` simSpeed (sim seconds per wall
second over the measure phase). gpu/rf = p50 of GPU ms per rendered frame (its draw + the draws until the next
rendered frame), i.e. per pair at 30 -> 60. NPU = summary `measure.fgMs.p50`. Commit = summary.json `build.gitSha`
(`!` = `build.gitDirty` true). -fgProfile = run.json `launchArgs`; "spans" = the job wrote
`frameGenBackend.gpuProfileMs`.

## iPhone 12 (iPhone13,2, iOS 26.6.1, wired), 720p 30 -> 60, the three launches F12 names

| Launch | Commit | -fgProfile | MetalFX colour | Job | Late / n | Sim speed | gpu/rf p50 ms | NPU p50 ms |
|---|---|---|---|---|---|---|---|---|
| `2026-10-02T07-34-47` | 4338e43 | no | rgba16f HDR | MetalFX E0 | 378 / 3598 | 0.901 | 35.27 | |
| | | | | MetalFX E1 | 418 / 3598 | 0.891 | 35.43 | |
| | | | | MetalFX E2 | 364 / 3598 | 0.904 | 35.05 | |
| | | | | MetalFX E3 | 364 / 3598 | 0.904 | 34.96 | |
| | | | | FUSION (COREML) E0 | 0 / 3598 | 0.995 | 16.13 | 9.82 |
| | | | | FUSION E1 | 0 / 3598 | 0.996 | 17.76 | 9.54 |
| | | | | FUSION E2 | 0 / 3599 | 0.995 | 18.27 | 9.42 |
| | | | | FUSION E3 | **973 / 3599** | 0.784 | 18.53 | 11.35 |
| `2026-10-02T08-13-15` | 94bf7c6 | no | 8-bit (ldr) | MetalFX E0 | 403 / 3598 | 0.895 | 35.46 | |
| | | | | MetalFX E3 | 390 / 3599 | 0.898 | 35.03 | |
| | | | | MetalFX native E0 | 1799 / 3598 | 0.664 | 58.27 | |
| | | | | MetalFX native E3 | 1799 / 3598 | 0.664 | 61.80 | |
| `2026-10-02T08-19-25` | 94bf7c6 | **yes** (`-fgProfile 1`) | 8-bit (ldr) | FUSION E3 | 0 / 3599 | 0.995 | 20.58 (profiled) | 9.47 |
| | | | | MetalFX E3 | **0 / 3598** | 0.995 | 34.14 (profiled) | |
| | | | | FUSION native E3 | 1800 / 3600 | 0.367 | 49.07 | 28.90 |
| | | | | MetalFX native E3 | 639 / 3598 | 0.845 | 100.04 | |

Colour from summary `frameGenBackend.model` ("colour rgba16f HDR in/out" for 07-34-47; "colour 8-bit as presented"
for both later launches). Baseline (no FG) jobs of 07-34-47: 0, 0, 1, 0 late.

What this settles:

- MetalFX (720p, 30 -> 60) was late in two of three launches (HDR 364-418 at E0-E3; 8-bit 403 at E0 and 390 at E3)
  and on time in the third (0 late at E3, 34.14 ms per pair). In the late launches the sim also ran slow (0.89-0.90 x
  real time vs 0.995 in the on-time launch and in every no-FG job).
- The on-time launch `08-19-25` is on the **same commit 94bf7c6 (clean)** as the late 8-bit launch `08-13-15`, six
  minutes later; the only launch-argument difference is `-fgProfile 1`. At 94bf7c6 the profiling flag does reach the
  MetalFX path: `Renderer.swift` (git show 94bf7c6) sets `profiling = frameGenProfile && fgOn && renderNewFrame &&
  sink == nil` with `fgOn = fg != nil || mfx != nil`, and the MetalFX branch calls `split("scene")` and
  `split("metalfx")`, so MetalFX ran with separate command buffers; its spans were not written (the profile sink is the
  FUSION `frameGenerator`, so the MetalFX job has no `gpuProfileMs`; the FUSION jobs do). "On another build" (s5:354,
  Table S8) is therefore wrong against `08-13-15`; it is only true against the HDR launch `07-34-47` (4338e43).
- FUSION E3 973 late is in `07-34-47` (4338e43, sim speed 0.784); FUSION E3 is 0 late in the profiled `08-19-25` and,
  per the paper, in the x3 of Table 3 (not recomputed here).
- The paper's "10-17 launch" for the iPhone 12 (plan item C15) has no file: the only iPhone 12 MetalFX jobs in RIOS are
  the 14 of 2026-10-02 (07-34-47, 07-49-49 native HDR matrix on d1d3dc2, 08-13-15, 08-19-25); the 2026-10-17 MetalFX
  launches are iPhone18,2.

## A19 Pro check: "2.2-2.4x our GPU time" (iPhone18,2, 720p E0 30 -> 60, 2026-10-07, x3)

| Launch (commit) | MetalFX gpu/rf p50 | FUSION SERIAL gpu/rf p50 | FUSION NPU p50 | MetalFX / FUSION GPU | MetalFX / (FUSION GPU + NPU) | Late MetalFX / FUSION |
|---|---|---|---|---|---|---|
| `2026-10-07T16-47-09` (e0aa545!) | 14.05 | 5.79 | 5.55 | 2.43 | 1.24 | 0 / 0 |
| `2026-10-07T16-50-48` (e0aa545!) | 14.13 | 5.87 | 5.55 | 2.41 | 1.24 | 0 / 0 |
| `2026-10-07T16-54-26` (e0aa545!) | 13.26 | 5.92 | 5.55 | 2.24 | 1.16 | 0 / 0 |
| `2026-10-17T05-22-27` (62438c6!, `-fgProfile 1`, spans) | 28.05 (profiled) | 7.23 (profiled) | 5.56 | n/a (profiled) | | 0 / 0 |

Same-launch ratios 2.24-2.43 confirm "2.2-2.4x" and "about 1.2x" with the NPU added (1.16-1.24); ranges 13.26-14.13
(MetalFX) and 5.79-5.92 (FUSION), sim speed 1.000 in all. ASYNC FUSION in the same launches: 6.43-6.56 ms (ratio to
MetalFX 2.0-2.2). Caveat: all three 10-07 launches report `build.gitDirty = true` (e0aa545!), as does the 10-17
profiled launch (62438c6!); the paper's Table S8 does not say so.
