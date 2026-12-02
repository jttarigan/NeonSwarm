# F16 data: FusionCore network, loss, training and deployed checkpoint

Every fact below is read from the file:line given (HEAD of branch `session4-ios-bringup`, 2026-12-01) or from a
command run 2026-12-01 (shown). The pilot was trained with the code of commit `22563df` (2026-09-21): its
`metrics.json` args hold exactly that version's options (no `born_window`, `aux_planes`, `fwd_warp`, `width`, `born_weight`
keys, which later commits added with defaults that reproduce the pilot). Where HEAD and `22563df` differ in line
numbers, both are given; the logic quoted is the same in both (checked with `git show 22563df:...`).

## Network I/O

| Fact | Value | Source |
|---|---|---|
| Input planes | 20 = f0 (3) + f1 (3) raw RGB 0..1 as presented; w0 (3) = f0 backward-warped to t with -mv0, w1 (3) = f1 warped with +mv1; m0 (4), m1 (4) = planes born, dying, particle, solid of t-1 and t+1, warped like their frame | `training/runs/pilot/fusion_core.md:3-12`; `training/nsfg/model.py:73` (cin = 6 + 6 + 2*4), `:87-92` |
| NPU-part layout | pixel_unshuffle by 4 -> 1x1 conv 320 -> 32, ReLU -> 5 residual blocks y = y + ReLU(conv3x3 32 -> 32) -> 1x1 conv 32 -> 64 (no activation) -> pixel_shuffle by 4 | `model.py:75-77, 97-100` (22563df: `:37-39, 55-56`) |
| Output planes | 4: blend-mask logit + RGB residual | `fusion_core.md:14`; `model.py:102-103` |
| Activations | ReLU in the body; sigmoid on the mask; output frame = clamp(mask * w0 + (1 - mask) * w1 + residual, 0, 1), done in the present shader on the phones | `model.py:98-99, 102-103`; `fusion_core.md:15` |
| Init | last conv zero-initialised, so training starts as the plain 50/50 blend of the warped frames | `model.py:78` |
| Warp | backward warp, bilinear `grid_sample`, border clamp; flow read at the target pixel q ("the usual first-order approximation") | `model.py:14-21, 24-29` (comment at `:28`) |
| Input born / dying planes | born = foreground & age < 1 frame dt (born_window 1, the pilot); dying = foreground & 0 < remaining <= 2 dt | `training/nsfg/data.py:71-72`; `metrics.json` args have no born_window (pilot = 1) |
| Parameters | 58 624 = inp 10 240 + 32 = 10 272; body 5 x (9 216 + 32) = 46 240; out 2 048 + 64 = 2 112 | state_dict of `training/runs/pilot/best.pt` (`torch.load`, numel per tensor), run 2026-12-01 |
| Cost | 3.362 GMAC per 720 x 1280 frame | `training/runs/pilot/metrics.json` "gmac": 3.3619968 |
| Core ML form | x [1, 320, H/4, W/4] float16 (space-to-depth CRD), y [1, 64, H/4, W/4]; fp16 | `fusion_core.md:3, 14`; `training/nsfg/export.py:7` |

## Loss and training

| Fact | Value | Source |
|---|---|---|
| Loss | per-pixel L1 averaged over RGB, weight = 1 + 4 x hot, hot = target-frame ground-truth particle OR born OR dying, dilated by a 5x5 max-pool (2-px glow halo); mean over pixels. Solid pixels are not up-weighted | `train.py:113-118` (22563df: `:90-93`); `--region-weight` default 4.0 `train.py:60`; `metrics.json` args "region_weight": 4.0; born_weight default 0 `train.py:70`, absent in pilot args |
| Target regions | particle = class 1; solid = class >= 2; born = foreground & age < dt; dying = foreground & 0 < remaining <= dt (target frame t; loss and metrics only, never an input) | `data.py:104-105` |
| Optimiser | AdamW, lr 3e-4, weight decay 1e-4 (PyTorch default betas) | `train.py:84` (22563df `:61`); `metrics.json` "lr": 0.0003 |
| Schedule | OneCycleLR, max_lr 3e-4, total_steps = iters (40 000), pct_start 0.05 (PyTorch defaults otherwise: cosine anneal) | `train.py:85` (22563df `:62`) |
| Batch | 4 triplets x 4 random 256 x 256 crops = 16 crops per step | `train.py:57-58`, `data.py:86, 107-114`; `metrics.json` "batch": 4, "crop": 256 |
| Iterations | 40 000 trained; validation every 2 000 iterations on 60 validation triplets (stride 5); checkpoint `best.pt` = highest val (whole + particle PSNR) | `train.py:57, 72, 124-132`; `metrics.json` "iters": 40000, "val_every": 2000, "val_items": 60 |
| **Checkpoint used** | `best.pt` is **iteration 30 000** (score 61.5227 = val whole 35.358 + particle 26.165, `log.csv` row 30000), not the final 40 000 | `torch.load('training/runs/pilot/best.pt')['iter']` = 30000, `['best']` = 61.5226968783671; `docs/quality/table8_pilot_sums.json` "iters": 30000; `training/runs/pilot/log.csv` |
| Test numbers | Table 8 = `metrics.json` "test", evaluated with `best.pt` (iteration 30 000) | `train.py:135-139`; `nsfg/regen_table8.py` (loads best.pt) |
| Data | train 16 sequences (seed 101), val 4 (seed 303), test 5 (seed 12345), 300 frames each -> 298 triplets per sequence (16 x 298 = 4 768 training triplets) | `datasets/pilot-v0/manifest.json` (split counts 16 / 4 / 5); `data.py:89` |
| Augmentation | none beyond random crops | `data.py:107-114` |
| Hardware | CUDA, torch 2.14.0+cu126, 4 172.7 s training (~92 crops/s) | `metrics.json` "device", "torch", "train_seconds"; `log.csv` crops_per_s |

## The deployed core is the pilot checkpoint

| Check (2026-12-01) | Result |
|---|---|
| md5 `models/fg/fusion_core.bin` | 5126e05c6a9a8afb1779c830228a6332 |
| md5 `training/runs/pilot/fusion_core.bin` | 5126e05c6a9a8afb1779c830228a6332 (same) |
| md5 of `assets/fg/fusion_core.bin` inside every stored APK (13: 9 in `build/apk/`, 3 in `build/apk-copies/`, `android/app/build/outputs/apk/release/app-release.apk`) and `android/app/build/intermediates/assets/release/mergeReleaseAssets/fg/fusion_core.bin` | 5126e05c6a9a8afb1779c830228a6332 in all (the debug APK has no fg asset) |
| sha256 `models/fg/fusion_core.bin` vs `models/fg/fusion_core_source.json` weightsSha256 | both 2a0f61d1cc5fee379f28c13858b8f9aaee2e850aedd1735289b68df8c0518277; source.json: run "pilot", exportCommit 1a79fed, deployedAtUtc 2026-10-02T07:29:34Z; the same source.json is bundled in the APKs and both iOS .app builds |
| `fusion_core.bin` vs `best.pt` weights | 117 248 bytes = 58 624 fp16 values; every tensor equals `best.pt` cast to fp16 (0 mismatching elements; layout from `models/fg/fusion_core.json` layers, filters [out, kh, kw, in] per `export.py:98-112`) |
| iOS: Core ML weights | `fusion_core.mlpackage/.../weights/weight.bin` md5 be3853e835a315dfc7c759fa6d808de8 in both `models/fg/` and `training/runs/pilot/`; the same md5 in `fusion_core.mlmodelc/weights/weight.bin` of `build/ios-device/.../NeonSwarm.app` (built 2026-11-13) and `build/ios-compilecheck/.../NeonSwarm.app` (2026-10-13) |
| Export path | `export.load_run()` loads `best.pt` (`export.py:67-72`); `tools/deploy_fg_model.sh:13-19, 30-36` copies run files to `models/fg/` and records the sha256 |

Contradictions with the Fable plan / paper: (1) "40 000 iterations" is the training length, but the evaluated and
deployed checkpoint is iteration 30 000 (best validation score); the paper's Table 8 caption "pilot model, 40 000
iterations" should say trained 40 000, checkpoint at 30 000. (2) The up-weighted region is particle, born and dying
(not solids), with a 2-px halo; the Fable row says this correctly. All other F16 facts in the plan (20 in, 4 out, ReLU,
L1 1 + 4, AdamW 3e-4 / 1e-4, one-cycle, 4 x 4 crops of 256, 58 624 parameters, md5 match) are confirmed.
