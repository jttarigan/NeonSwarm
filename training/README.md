# NeonSwarm — frame-generation training (pilot)

Trains the simulation-aware interpolator on a ground-truth capture dataset and reports, on the test split
(benchmark seed 12345), PSNR for the model and for the no-learning baselines — whole frame and on the particle /
solid / born / dying regions. Runs on any PC with an NVIDIA GPU (built for an RTX 3060 Ti), on Linux, or on a Mac.

## On the Windows PC (RTX 3060 Ti)

1. Copy the whole `NeonSwarm-training` folder to the PC (USB drive, network share, or the zip). It already
   contains the dataset in `data\pilot-v0` (~7 GB).
2. Double-click **`setup_windows.bat`** — once, ~5 min, ~3 GB download. It needs a recent NVIDIA driver and
   nothing else: no Python, no CUDA toolkit, no admin rights (everything goes into `.venv` in this folder).
   It ends with a line like `device: cuda — NVIDIA GeForce RTX 3060 Ti` and a speed estimate.
   If it says *no CUDA GPU visible*: update the NVIDIA driver and run it again.
3. Double-click **`smoke_test.bat`** — 2 minutes, proves the whole pipeline end to end.
4. Double-click **`train.bat`** — the real run (40 000 iterations). Closing the window is safe:
   starting `train.bat` again resumes from the last checkpoint.
5. Copy `runs\pilot` back to the Mac into `NeonSwarm/training/runs/`. It holds `metrics.json` (the numbers),
   `log.csv` (training curve), `best.pt` (weights) and `model.onnx` (for the Core ML / NNAPI conversion).

## Dated packages (since 2026-10-13): what the PC should run

The packaging and import scripts named here (`make_training_*.sh`, `import_training_results.sh`) are not in this copy; `run_queue.bat` runs the same jobs.

`tools/make_training_dated.sh` builds `build/NeonSwarm-training-<date>/` (+ `.zip`): a folder that goes INSIDE the PC's
`NeonSwarm-training` folder and carries its own copy of `nsfg/`, so an older copy can't be trained by mistake. The
user double-clicks only `RUN-TRAINING-<date>.bat`: every planned run that isn't finished yet (cheaper half-resolution
cores first, then the born-pixel fixes, then the ablations; the tables below), with Windows kept awake while it trains,
and at the end `results-<date>.zip` in the dated folder (`PACK-RESULTS-<date>.bat` packs early). Plain-language steps
for the author are in its `README-<date>.txt`. On the Mac: `tools/import_training_results.sh path/to/results-<date>.zip`.

## Second round (after the pilot, 2026-09-23): the unattended queue

The pilot beat the mv-warp baseline everywhere except on **born** pixels. `python -m nsfg.diagnose` (test split)
showed why: (1) the backward warp samples the motion vector at the *target* pixel, where a newly born object was
never present, so the warped f1 does not contain born objects at their time-t position — a perfect blend mask
would gain nothing (warped-f1-alone born PSNR == mv-warp blend, 14.8 dB), and the born input plane only covers
23 % of the target born pixels (45 % with a 2-frame window, 13 % on EXTREME motion); (2) with born pixels at
0.1–0.25 % of a frame and `--region-weight 4`, the model traded them away: on SLOW/MEDIUM motion it is 1–2 dB
*worse* than the untrained warp on born pixels. `--fwd-warp` adds forward-warped (splatted) frames + planes that
place single-frame objects exactly (`model.splat`, brightness-weighted); `--born-window 2`, `--aux-planes` and
`--born-weight` address the input coverage and the loss.

`run_queue.bat` runs the born-pixel fixes and then the paper ablations back to back (~11 h on an RTX 3060 Ti, 9
runs); finished runs are skipped, so it can be stopped and restarted at any time. Then `pack_results.bat` →
`results.zip` (a few MB) → on the Mac `tools/import_training_results.sh`.

Updating a PC that already has the folder: `tools/make_training_update.sh` builds
`build/NeonSwarm-training-update.zip` (code only); extract it INTO the existing `NeonSwarm-training` folder,
replacing files. The dataset and `.venv` stay as they are.

| run | flags | question |
|---|---|---|
| `fwd-born2-aux-w32` | `--fwd-warp --born-window 2 --aux-planes --born-weight 32` | everything at once (4.07 GMAC — over the 3.7 budget, shrink `width` later if it wins) |
| `fwd` | `--fwd-warp` | does exact placement alone fix born pixels? |
| `born2` | `--born-window 2` | the pilot's born plane flags objects < 1 frame old, but the *other* input frame is 2 frames away — with window 2 the plane marks the objects absent from it (the dying plane already works this way, and dying gained 2.8 dB) |
| `bornw32` | `--born-weight 32` | the loss weight alone (stops the trade-away) |
| `born2-aux` | `--born-window 2 --aux-planes` | plus continuous age / remaining-lifetime planes (`youth`, `doom`) |
| `born2-aux-w32` | … `--born-weight 32` | window + aux planes + loss weight, no forward warp |
| `no-mv` | `--no-mv` | what do the engine motion vectors buy? |
| `no-masks` | `--no-masks` | what do the birth/death/class masks buy? |
| `no-mv-no-masks` | `--no-mv --no-masks` | the "blind" interpolator |

Any of these also runs by hand: `train.bat --name <run> <flags>`.

Useful options: `--iters 100000`, `--batch 8` (12 GB VRAM is plenty), `--workers 12` (CPU threads that decode
PNGs — if the crops/s figure in the progress line is far below the speed `setup` reported, the CPU is the
bottleneck: raise this).

Linux: `./setup_linux.sh`, then `./train.sh` (same arguments).

## What is being trained

`nsfg/model.py`: both rendered frames (t−1, t+1) are warped to the target time with the **engine's** motion
vectors (a GPU shader on the phone, `grid_sample` here); a convolution-only network (58.6 k parameters,
3.36 GMAC per 720×1280 frame — inside the ~3.7 GMAC the Poco's NPU ran in 4.25 ms) fuses them using the
birth / death / class masks and outputs a blend mask + RGB residual. It is zero-initialised, so training
starts exactly at the "mv-warp blend" baseline and can only be credited with what it adds on top.

Reference numbers before any training (pilot-v0 test split, whole-frame PSNR): repeat 21.4 dB, blend 23.5 dB,
engine-mv warp + blend 28.9 dB; on born pixels 12.5 / 12.9 / 15.0 dB — that region is where learning has to help.

## For the phones: `python -m nsfg.export --run runs/<name>`

Writes the NPU part (`FusionCore`: space-to-depth → convs → depth-to-space; the warp and the final blend are the
present shader's job) as `fusion_core.onnx`, `fusion_core.mlpackage` (Core ML, fp16, iOS 17+; the convolutions
only — x/y are already space-to-depth, CRD, and the app's shaders rearrange, because `pixel_unshuffle`/
`pixel_shuffle` inside the model cost a third of its Neural Engine time) and
`fusion_core.json` + `.bin` (layer manifest + fp16 weights in NNAPI order, for building the graph with the NNAPI C
API directly), plus `fusion_core.md` with the input-channel contract. Every artefact is checked against PyTorch;
the Core ML package is also timed on this Mac (pilot: 4.3 ms per 720×1280 frame on the M5's Neural Engine with
Python overhead; from Swift with IOSurface tensors 1.63 ms, vs 2.48 ms for the older export with the shuffles
inside). `fusion_core.json` carries a machine-readable `contract` (input groups, planes, born
window, motion-vector units, warp/output convention) the app shaders are built from, and
`fusion_core_testvec.bin` feeds the C++ host test (`runtime/tests/fusion_core_test.cpp`). The manifest's
space-to-depth layers are PyTorch-ordered (CRD); NNAPI's own ops are DCR, so the Android runtime rearranges in
its shaders — never map those two layers onto NNAPI ops.

## Cheaper cores: cost knobs, the latency sweep and `run_queue_cost.bat` (2026-10-02)

`--width` (32), `--depth` (5), `--scale` (space-to-depth block, 4) and `--fuse-down` (1; 2 = the NPU part runs at
half resolution on 2×2-averaged inputs and its mask/residual are upsampled bilinearly) change only the NPU part's
cost; `FusionNet.from_args` rebuilds any run from its saved args. Before training any of them, time them on the
phones: `python -m nsfg.cost_sweep` exports random-weight candidates to `../build/fg_sweep` (pilot 3.36 GMAC; e.g.
`fuse_down 2` 0.84, width 16 1.02, block 8 1.37 at 720×1280; also 1168×2528), then `tools/ios_fg_sweep.sh` /
`tools/android_fg_sweep.sh`. **iPhone 12 sweep (2026-10-02):** Neural Engine time follows the input tensor size, not
GMAC — width/depth cuts at full resolution stay at 5.9–6.8 ms (pilot 6.6), half-resolution cores run in 1.4–2.3 ms
(`fuse_down 2`, width 48: 2.26 ms; width 16: 1.42 ms); width 32 on the 160×90 grid is rejected by the ANE compiler
(CPU fallback, as on the M5). So `run_queue_cost.bat` (start it after `run_queue.bat` has finished, ~3 h) trains
`cost-fd2-w48`, `cost-fd2-w16`, `cost-fd2-s8`. Judge each against the pilot's test PSNR (whole/particle/born)
next to its sweep latency.

## Into the apps: `tools/deploy_fg_model.sh <name>`, then rebuild

Copies the export to `models/fg/`, which both apps bundle (iOS: `fusion_core.mlmodelc` + `fusion_core.json`;
Android: APK assets `fg/`). A config selects it with `"frameGenModel": "FUSION"` (`bench-S2P2-r30p60-coreml` on
iOS, `bench-S2P2-r30p60-fgnet` on Android). Contracts with forward-warp inputs (`--fwd-warp`) are refused by the
apps until the scatter pass exists. On iOS a pushed `Documents/models/fusion_core.mlmodelc` + `.json` wins over the
bundle (compile with `xcrun coremlcompiler compile fusion_core.mlpackage <dir>`).

Check an app against PyTorch: launch with `-fgDumpFrom <tick> -fgDumpCount <n>` (iOS) or
`--ei fgDumpFrom <tick> --ei fgDumpCount <n>` (Android), then
`python -m nsfg.verify_runtime <job dir>/fgdump --run runs/<name> [--capture <ground-truth capture>]`. It compares
each stage on its own inputs (planes, packed input, NPU output, recombination) and, with a capture of the same
config, the rendered frames and the PSNR against the real middle frame next to the offline model.

Dataset format: `docs/ARCHITECTURE.md` (capture format_version 2) in the repo; generator: `tools/make_dataset.py`.
