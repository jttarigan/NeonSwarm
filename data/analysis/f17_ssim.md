# F17 data: SSIM by region (Table 8 regions) and Table 9 at stride 1

Script `tools/f17_ssim_by_region.py` (docstring names F17), run 2026-12-01 on the Mac CPU, one process, 4 threads,
`NSFG_DEVICE=cpu`, torch 2.8.0 (`training/.venv`), 896 s:
`training/.venv/bin/python tools/f17_ssim_by_region.py --out docs/re/RE-20261201-1/data/f17_ssim.json`.
Raw sums (per sequence, per region, per predictor: SSIM-map sums, squared-error sums, pixel counts, Table 9
accumulators) are in `docs/re/RE-20261201-1/data/f17_ssim.json`. LPIPS skipped (needs a download).

**Same inputs as Table 8** (`training/nsfg/regen_table8.py`, `docs/quality/table8_pilot_sums.json`): checkpoint
`training/runs/pilot/best.pt` (iteration 30 000), `datasets/pilot-v0` test split (5 sequences, seed 12345,
298 triplets each, stride 1 = 1 490 triplets, full 720 x 1280 frames), predictors model / mv_warp_blend / blend /
repeat, region masks = the target frame's ground-truth planes from `nsfg.data.Triplets` (particle, solid, born, dying).
Check: the script's pooled PSNR reproduces Table 8 to two decimals in all 20 cells (whole 30.90 / 28.83 / 23.54 /
21.41; born 14.54 / 14.80 / 12.87 / 12.37, etc.). Region pixel counts over all frames: whole 1 373 184 000, particle
69 519 801, solid 185 823 115, born 2 486 958, dying 262 312.

**SSIM definition.** Wang et al. (2004) SSIM with data range L = 1 (8-bit frames as presented, sRGB-encoded, scaled to
0..1), Gaussian window 11 x 11, sigma 1.5, C1 = (0.01 L)^2, C2 = (0.03 L)^2; local means, variances and covariance by
separable Gaussian filtering with reflect padding, so the SSIM map covers every pixel. Primary: per-channel SSIM maps
of R, G, B averaged over the channels (the analogue of Table 8's channel-averaged squared error). Secondary: SSIM of
luma Y = 0.299 R + 0.587 G + 0.114 B. Region SSIM = mean of the per-pixel SSIM map over the region's pixels, pooled
over all test frames (pixel-weighted, as Table 8 pools squared error). Self-test in the script: filtered statistics
vs a brute-force windowed sum on a 24 x 20 random pair, max difference 1.6e-6; SSIM(x, x) = 1 exactly.
Caveat: an 11 x 11 window around a born or particle pixel also covers the background around it, so region SSIM
measures the neighbourhood's structure, not the region's pixels alone (born objects are a few pixels wide).

## SSIM by region (test split, stride 1; RGB-mean SSIM, luma SSIM in brackets)

| Region | FusionCore (pilot) | engine-mv warp + blend | blend | repeat |
|---|---|---|---|---|
| whole frame | **0.935** (0.936) | 0.892 (0.893) | 0.687 (0.693) | 0.670 (0.675) |
| particle | **0.675** (0.670) | 0.596 (0.593) | 0.254 (0.250) | 0.235 (0.230) |
| solid | **0.933** (0.933) | 0.896 (0.896) | 0.440 (0.445) | 0.372 (0.376) |
| born | **0.389** (0.379) | 0.363 (0.356) | 0.068 (0.060) | 0.055 (0.048) |
| dying | **0.926** (0.928) | 0.875 (0.876) | 0.720 (0.727) | 0.710 (0.715) |

Four-decimal values: model 0.9352 / 0.6745 / 0.9328 / 0.3890 / 0.9261; mv_warp_blend 0.8921 / 0.5964 / 0.8963 /
0.3631 / 0.8746 (whole / particle / solid / born / dying).

**Born pixels disagree with PSNR.** On PSNR the model is 0.26 dB below the untrained warp on born pixels (14.54 vs
14.80); on SSIM it is above it (0.389 vs 0.363, luma 0.379 vs 0.356). Per sequence (RGB SSIM, model vs warp, born):
SLOW 0.609 vs 0.688 (below), MEDIUM 0.535 vs 0.483, FAST 0.337 vs 0.275, EXTREME 0.162 vs 0.133, S3P3-MEDIUM 0.504 vs
0.483 (above). So under SSIM the model trails the warp on born pixels only at SLOW. With the window caveat above, this
likely reflects the model's better reconstruction of the born object's surroundings rather than the born pixels
themselves; it does not rescue the PSNR finding, but "learned refinement loses on born pixels" holds for PSNR, not
for SSIM. Per-sequence SSIM, all regions (model / warp): SLOW whole 0.969 / 0.962, particle 0.850 / 0.845; MEDIUM
0.957 / 0.924, 0.761 / 0.651; FAST 0.930 / 0.875, 0.579 / 0.470; EXTREME 0.897 / 0.825, 0.389 / 0.330; S3P3-MED
0.922 / 0.873, 0.729 / 0.639.

## Table 9 at stride 1 (same code as `nsfg.diagnose`, 298 triplets per preset; stride-5 values of `docs/quality/diagnose_born_regen.json` in brackets)

| | SLOW | MEDIUM | FAST | EXTREME | S3P3-MED | ALL |
|---|---|---|---|---|---|---|
| mv-warp blend, born PSNR dB | 17.82 (17.67) | 16.18 (16.11) | 14.27 (14.28) | 13.03 (13.02) | 16.27 (16.17) | 14.80 (14.77) |
| pilot model, born PSNR dB | 15.97 (15.76) | 15.83 (15.72) | 14.26 (14.30) | 13.08 (13.04) | 15.66 (15.53) | 14.54 (14.49) |
| warped f1 alone, born PSNR dB | 18.95 (18.87) | 16.25 (16.23) | 14.20 (14.19) | 12.95 (12.92) | 16.16 (16.11) | 14.78 (14.76) |
| born-plane coverage w1 -> w2 % | 39.1 -> 78.7 (39.4 -> 78.8) | 31.5 -> 63.8 (32.8 -> 63.9) | 18.6 -> 37.4 (18.1 -> 36.6) | 6.6 -> 13.3 (6.6 -> 13.3) | 30.8 -> 60.8 (31.3 -> 60.8) | 22.5 -> 44.9 (22.8 -> 44.9) |
| unwarped 9-px coverage w1 -> w2 % | 48.2 -> 96.0 | 46.4 -> 92.1 | 37.9 -> 74.9 | 21.9 -> 42.6 | 47.5 -> 91.2 | 38.2 -> 74.8 |
| born px per frame / share % | 819 / 0.089 | 1 308 / 0.142 | 1 621 / 0.176 | 2 381 / 0.258 | 2 216 / 0.240 | 1 669 / 0.181 |

Repeat / blend / raw f1 born PSNR (ALL): 12.37 / 12.87 / 12.60 dB. At stride 1 the ALL born PSNR equals Table 8's
born row (14.80 warp, 14.54 model), as it must (same triplets). Effects on the paper's rounded Table 9: SLOW warp
17.7 -> 17.8, model 15.8 -> 16.0; MEDIUM 16.1 -> 16.2, 15.7 -> 15.8; S3P3 16.2 -> 16.3, 15.5 -> 15.7; FAST and EXTREME
unchanged to one decimal (13.0 -> 13.1 for the model at EXTREME), coverage rows within 1.3 points (MEDIUM w1 33 -> 32 %,
FAST 18 -> 19 % / 37 %; S3P3 31 %). Coverage overall 22.5 % (s8 text "23 %") -> 45 % unchanged. "warped t+1 alone
scores the same as the warp blend" holds at stride 1 (14.78 vs 14.80 dB). At stride 1 the model is no longer below
the warp at FAST (14.26 vs 14.27) and is 0.05 dB above it at EXTREME (13.08 vs 13.03); the born deficit sits in SLOW,
MEDIUM and S3P3-MEDIUM.
