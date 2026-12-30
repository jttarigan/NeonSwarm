# F04: post-reset POCO GPU time per FG pair vs native, every pipeline, k = 64–256

Serves the revision plan of 2026-12-01, item F04 (check "every pipeline, k = 64–256, +5.0–6.2 ms" and add k = 64 and ASYNC, which
Table S4 lacks). Generated 2026-12-01 by `tools/f04_pair_cost.py` (wraps `tools/s53_table.py` collect(), same §5.3
definitions). Runs: `results/android/NeonSwarmResults/2026-11-25T07-55-37Z`, `2026-11-25T08-18-08Z`, `2026-11-25T08-40-09Z`
(battery, 11-25, brightness pinned, build afc7521, rotated order). Pair − native is paired within each launch (same k);
"pair vs 2 × native" = pair / (2 × native) − 1. Clock = GPU clock p50 per job from each run's gpufreq.txt.

**Result:** FG pair − native = **+5.01 to +6.16 ms** over every FG pipeline and k measured (SERIAL +5.21 to +6.16,
ASYNC +5.01 to +6.05, ASYNC2 +5.14 to +5.98): the paper's "+5.0–6.2 ms" holds for these launches. The pair costs
12–18 % (k = 64), 28–29 % (k = 128), 33 % (k = 192) and 35–36 % (k = 256) less GPU time than two native frames. Native
jobs ran at 740 MHz p50; FG jobs at 740 except SERIAL at k = 64 (661 MHz p50) — so "with the GPU at 661–740 MHz", not
"at a fixed clock". The plan's unpaired k = 64 range "4.9–5.9" is 5.01–5.82 when paired within launch.

**Not run on 11-25:** FG-SERIAL k = 192, FG-ASYNC k = 192 (and N30 k = 192); no k = 512 post-reset. The 11-29 launches
add only native and ASYNC2 at k = 192/256, at 601 MHz (see table4_boundary.md), so they are not mixed in here.

| k | native N60 GPU ms (clock) | mode | pair GPU ms (clock) | pair − native ms | pair vs 2 × native | late % | speed | n |
|---|---|---|---|---|---|---|---|---|
| 64 | 7.7–7.8 (740) | FG-SERIAL | 13.0 (661) | +5.21 to +5.24 | -16 % | 0.11–0.14 | 1.00 | 3 |
| 64 | 7.7–7.8 (740) | FG-ASYNC | 12.7–12.8 (740) | +5.01 to +5.08 | -18 to -17 % | 0.08–0.14 | 1.00 | 3 |
| 64 | 7.7–7.8 (740) | FG-ASYNC2 | 13.5–13.6 (740) | +5.78 to +5.82 | -13 to -12 % | 0.00 | 1.00 | 3 |
| 64 | 7.7–7.8 (740) | N30 | 9.0 (601/621/681) | +1.21 to +1.29 | -42 % | 0.00 | 1.00 | 3 |
| 128 | 12.0–12.1 (740) | FG-SERIAL | 17.3 (740) | +5.24 to +5.31 | -28 % | 10.52–11.83 | 1.00 | 3 |
| 128 | 12.0–12.1 (740) | FG-ASYNC | 17.2 (740) | +5.10 to +5.25 | -29 to -28 % | 5.91–6.80 | 1.00 | 3 |
| 128 | 12.0–12.1 (740) | FG-ASYNC2 | 17.2 (740) | +5.14 to +5.22 | -29 to -28 % | 0.00 | 1.00 | 3 |
| 128 | 12.0–12.1 (740) | N30 | 12.7–12.8 (740) | +0.65 to +0.77 | -47 % | 0.00 | 1.00 | 3 |
| 192 | 16.2 (740) | FG-ASYNC2 | 21.8 (740) | +5.60 to +5.62 | -33 % | 0.00–0.03 | 1.00 | 3 |
| 256 | 20.5–20.6 (740) | FG-SERIAL | 26.7 (740) | +6.10 to +6.16 | -35 % | 50.00 | 0.65–0.66 | 3 |
| 256 | 20.5–20.6 (740) | FG-ASYNC | 26.6 (740) | +6.00 to +6.05 | -35 % | 50.00 | 0.66 | 3 |
| 256 | 20.5–20.6 (740) | FG-ASYNC2 | 26.5 (740) | +5.86 to +5.98 | -36 to -35 % | 0.92–3.28 | 1.00 | 3 |
| 256 | 20.5–20.6 (740) | N30 | 21.4–21.5 (740) | +0.77 to +0.90 | -48 % | 0.00–0.03 | 1.00 | 3 |

FG pair − native over every FG pipeline and k above: +5.01 to +6.16 ms (per pipeline: SERIAL +5.21 to +6.16; ASYNC +5.01 to +6.05; ASYNC2 +5.14 to +5.98).
Not run in these launches: FG-SERIAL k192, FG-ASYNC k192, N30 k192.
