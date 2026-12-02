# New Table 4: POCO boundary cells by clock state (FABLE_LENGTH_20261201.md §3, row "S4 + F03")

Generated 2026-12-01 by `tools/table4_boundary.py --n03` (uses `tools/s53_table.py` collect() for GPU/pair, NPU, late %
and speed; `tools/clock_vs_temp.py` job_record() for the clock and battery temperature; `tools/ks_reanalysis.py`
analyse() for mJ per frame = time-integrated whole-device power × mean callback interval, after the frozen burst rule,
battery launches only).

Definitions: GPU ms/pair = p50 of the GPU time per rendered frame including the draws until the next one (§5.3; for
native = one frame); NPU = p50 fg_ms; late % = Android long_frame (callback interval > 1.5 periods); speed = sim s /
wall s. Clock = per launch, the job's state from the Perfetto trace: "740" = ≥ 90 % of the job at 740 MHz (a 265 MHz
trace artefact excluded, see clock_vs_temp.md), "601" = ceiling 601 MHz. Battery = frames.csv battery_temp_c over the
cell's jobs (lowest start to highest max). "E1 out" = the job's only unit tripped the burst rule (no energy).
The 10-25 launches ran on the charger (no energy). On-time rule (§5.3): late ≤ 1 % and speed ≥ 0.99.

Reading: break-even at k = 192 (native not on time, ASYNC2 on time in every launch) holds where the GPU had a 740 MHz
ceiling (11-25 ×3; and 12-01 N03 ×6, addendum) and fails at 601 MHz (10-25 ×1, 11-29 ×3: ASYNC2 2.0–11.4 % late). At
k = 256 nothing is on time in any sitting except ASYNC2 in one of three 11-25 launches (0.92 %).

Sources: runs listed under "Jobs per cell", all in `results/android/NeonSwarmResults/`; Perfetto traces in
`results/android/perfetto/`. Values agree with Table S4 (s5:270-282) and RESULTS_POCO_20261125/29.md where they overlap
(e.g. 11-29 native k192 16.2–19.7 ms, 0.06–0.11 %, 0.79–0.95; mJ 49.1/50.5/50.2 and 67.1/67.7/66.3); 11-25 native
k256 GPU/pair is 20.5–20.6 here vs 20.6 in Table S4 (rounding: the three launches are 20.55, 20.57, 20.63 ms).

| k | sitting | native: GPU ms/pair · late % · speed | ASYNC2: GPU ms/pair + NPU · late % · speed | GPU clock MHz (native; ASYNC2), per launch | battery °C, min start – max (native; ASYNC2) | mJ/frame native; ASYNC2 (per launch) |
|---|---|---|---|---|---|---|
| 192 | 2026-10-25 pre-reset, charger (n = 1; 1) | 19.8 · 0.17 · 0.78 | 26.8 + 5.8 · 11.38 · 0.98 | 265 (0 clock events; Table S4 treats it as a trace artefact); 601 | 39.4; 40.4 | –; – |
| 192 | 2026-11-25 post-reset, battery (n = 3; 3) | 16.2 · 0.00–0.08 · 0.95 | 21.8 + 5.4–5.5 · 0.00–0.03 · 1.00 | 740, 740, 740; 740, 740, 740 | 31.7–33.0; 32.2–33.3 | 43.7, 43.6, 45.5; 65.7, 64.8, 64.4 |
| 192 | 2026-11-29 post-reset, battery (P1) (n = 3; 3) | 16.2–19.7 · 0.06–0.11 · 0.79–0.95 | 22.5–26.6 + 5.5–5.6 · 1.97–7.27 · 0.99–1.00 | 740, 601, 601; 740 54 % / 601 46 %, 601, 601 | 33.6–38.5; 34.2–39.5 | 49.1, 50.5, 50.2; 67.1, 67.7, 66.3 |
| 256 | 2026-10-25 pre-reset, charger (n = 3; 3) | 24.8–25.1 · 88.26–91.34 · 0.63–0.64 | 32.7–32.8 + 5.3–6.1 · 31.23–31.68 · 0.82–0.86 | 601, 601, 601; 601, 601, 601 | 35.5–39.4; 35.5–39.4 | –; – |
| 256 | 2026-11-25 post-reset, battery (n = 3; 3) | 20.5–20.6 · 0.14–1.33 · 0.75–0.76 | 26.5 + 5.4–5.5 · 0.92–3.28 · 1.00 | 740, 740, 740; 740, 740, 740 | 31.1–33.0; 30.0–32.8 | 54.3, 54.3, 54.8; 67.7, 67.6, 67.9 |
| 256 | 2026-11-29 post-reset, battery (P1) (n = 3; 3) | 25.1 · 87.48–97.95 · 0.62–0.63 | 32.2–32.4 + 5.6–5.8 · 30.40–31.20 · 0.85 | 601, 601, 601; 601, 601, 601 | 34.2–38.5; 35.7–38.5 | E1 out, 63.2, 62.2; 75.1, 76.0, 75.8 |

Addendum (not one of the six rows): N03 cold-to-warm launches of 2026-12-01, k = 192 only.

| k | sitting | native: GPU ms/pair · late % · speed | ASYNC2: GPU ms/pair + NPU · late % · speed | GPU clock MHz (native; ASYNC2), per launch | battery °C, min start – max (native; ASYNC2) | mJ/frame native; ASYNC2 (per launch) |
|---|---|---|---|---|---|---|
| 192 | 2026-12-01 N03, battery (n = 6; 6) | 16.2–16.3 · 0.00–0.06 · 0.95 | 21.8–21.9 + 5.3–5.4 · 0.00–0.03 · 1.00 | 740, 740, 740, 740, 740, 740; 740, 740, 740, 740, 740, 740 | 25.1–29.6; 25.0–29.1 | 46.2, 45.6, 46.3, 46.7, 46.2, 46.7; 68.1, 68.9, 67.4, 67.1, 66.7, 66.5 |

Jobs per cell:
- k192 2026-10-25 pre-reset, charger N60: 2026-10-25T08-10-55Z/01-S2P2-E4-k192
- k192 2026-10-25 pre-reset, charger FG-ASYNC2: 2026-10-25T08-10-55Z/03-S2P2-E4-k192-r30p60-fgnet-async2
- k192 2026-11-25 post-reset, battery N60: 2026-11-25T07-55-37Z/16-S2P2-E4-k192, 2026-11-25T08-18-08Z/15-S2P2-E4-k192, 2026-11-25T08-40-09Z/14-S2P2-E4-k192
- k192 2026-11-25 post-reset, battery FG-ASYNC2: 2026-11-25T07-55-37Z/17-S2P2-E4-k192-r30p60-fgnet-async2, 2026-11-25T08-18-08Z/16-S2P2-E4-k192-r30p60-fgnet-async2, 2026-11-25T08-40-09Z/15-S2P2-E4-k192-r30p60-fgnet-async2
- k192 2026-11-29 post-reset, battery (P1) N60: 2026-11-29T09-48-14Z/01-S2P2-E4-k192, 2026-11-29T09-54-56Z/04-S2P2-E4-k192, 2026-11-29T10-01-52Z/03-S2P2-E4-k192
- k192 2026-11-29 post-reset, battery (P1) FG-ASYNC2: 2026-11-29T09-48-14Z/02-S2P2-E4-k192-r30p60-fgnet-async2, 2026-11-29T09-54-56Z/01-S2P2-E4-k192-r30p60-fgnet-async2, 2026-11-29T10-01-52Z/04-S2P2-E4-k192-r30p60-fgnet-async2
- k256 2026-10-25 pre-reset, charger N60: 2026-10-25T08-00-43Z/01-S2P2-E4-k256, 2026-10-25T08-04-03Z/02-S2P2-E4-k256, 2026-10-25T08-07-23Z/01-S2P2-E4-k256
- k256 2026-10-25 pre-reset, charger FG-ASYNC2: 2026-10-25T08-00-43Z/02-S2P2-E4-k256-r30p60-fgnet-async2, 2026-10-25T08-04-03Z/01-S2P2-E4-k256-r30p60-fgnet-async2, 2026-10-25T08-07-23Z/02-S2P2-E4-k256-r30p60-fgnet-async2
- k256 2026-11-25 post-reset, battery N60: 2026-11-25T07-55-37Z/14-S2P2-E4-k256, 2026-11-25T08-18-08Z/13-S2P2-E4-k256, 2026-11-25T08-40-09Z/12-S2P2-E4-k256
- k256 2026-11-25 post-reset, battery FG-ASYNC2: 2026-11-25T07-55-37Z/08-S2P2-E4-k256-r30p60-fgnet-async2, 2026-11-25T08-18-08Z/07-S2P2-E4-k256-r30p60-fgnet-async2, 2026-11-25T08-40-09Z/06-S2P2-E4-k256-r30p60-fgnet-async2
- k256 2026-11-29 post-reset, battery (P1) N60: 2026-11-29T09-48-14Z/03-S2P2-E4-k256, 2026-11-29T09-54-56Z/02-S2P2-E4-k256, 2026-11-29T10-01-52Z/01-S2P2-E4-k256 (burst rule tripped units: 1/1)
- k256 2026-11-29 post-reset, battery (P1) FG-ASYNC2: 2026-11-29T09-48-14Z/04-S2P2-E4-k256-r30p60-fgnet-async2, 2026-11-29T09-54-56Z/03-S2P2-E4-k256-r30p60-fgnet-async2, 2026-11-29T10-01-52Z/02-S2P2-E4-k256-r30p60-fgnet-async2
- k192 2026-12-01 N03, battery N60: 2026-12-01T06-59-07Z/01-S2P2-E4-k192, 2026-12-01T07-02-50Z/02-S2P2-E4-k192, 2026-12-01T07-06-31Z/01-S2P2-E4-k192, 2026-12-01T07-10-26Z/02-S2P2-E4-k192, 2026-12-01T07-14-08Z/01-S2P2-E4-k192, 2026-12-01T07-17-57Z/02-S2P2-E4-k192
- k192 2026-12-01 N03, battery FG-ASYNC2: 2026-12-01T06-59-07Z/02-S2P2-E4-k192-r30p60-fgnet-async2, 2026-12-01T07-02-50Z/01-S2P2-E4-k192-r30p60-fgnet-async2, 2026-12-01T07-06-31Z/02-S2P2-E4-k192-r30p60-fgnet-async2, 2026-12-01T07-10-26Z/01-S2P2-E4-k192-r30p60-fgnet-async2, 2026-12-01T07-14-08Z/02-S2P2-E4-k192-r30p60-fgnet-async2, 2026-12-01T07-17-57Z/01-S2P2-E4-k192-r30p60-fgnet-async2
