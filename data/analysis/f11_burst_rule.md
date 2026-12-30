# F11: energy with and without the frozen burst rule, every affected cell

Serves the revision plan of 2026-12-01, item F11 (§4.3 promises "results are shown with and without it where it changes a cell").
Generated 2026-12-01 by `tools/f11_burst_rule.py` (uses `tools/energy_rule.py` evaluate() / tripped_frames() and
`tools/ks_reanalysis.py` analyse(); power = time integral of the logged power, sample and hold; mJ/frame = power × mean
callback interval). Sources: the run folders named in each table, `results/android/NeonSwarmResults/`.

## Where the rule changes a cell (summary)

| paper cell | with the rule (paper) | without the rule | note |
|---|---|---|---|
| Table 5 copies only, blend v1 | n = 3 each (as printed) | unchanged if run.json rejections are kept; with every launch: copies n = 4, mode − control 0.034 [0.003–0.452] W; blend n = 5, +1.427 [1.006–1.690] W | the 09-19 launches the rule rejects were also rejected by hand (run.json) |
| Table 5 FUSION | 3 launches | unchanged | rule passes all three |
| Table 6 LOW_POWER (rule rejects `2026-10-04T17-49-11Z`, `2026-10-16T06-14-56Z`) | ASYNC 22.3–23.8, SERIAL 27.2–28.4, control 19.3–20.4 mJ (n = 3) | n = 5: ASYNC 22.3–23.8, SERIAL 27.2–37.3, control 19.3–24.7 mJ; SERIAL W 1.20–2.19, late 282–1510 | ASYNC unchanged; SERIAL and control ranges widen |
| Table 6 SUSTAINED | n = 3 | unchanged | no launch rejected |
| Table S9 SUSTAINED burst off (rule rejects `2026-10-04T17-45-32Z`, E1) | 2 · +1.34 [1.28–1.41] W | 3 · +1.41 [1.28–2.03] W | |
| Table S9 FAST_SINGLE_ANSWER (rule rejects `2026-10-04T17-38-33Z`, E2) | 2 · +1.56 [1.53–1.58] W | 3 · +1.53 [1.53–1.58] W | |
| Table S9 SUSTAINED (default), LOW_POWER | 4 · +1.34; 3 · +0.12 | unchanged (the extra launches there are run.json rejections, not the rule) | every launch: 5 · +1.32 [1.18–1.36]; 4 · +0.13 [0.09–0.52] |
| Table 7 fixed FG-ASYNC SUSTAINED (6/26 units tripped) | 81.4 mJ | 83.7 mJ (k = 64: 70.9 vs 65.7; k = 256: 109.8 vs 104.3) | |
| Table 7 fixed FG-ASYNC LOW_POWER (3/26) | 65.9 mJ | 66.4 mJ | |
| Table 7 fixed FG-ASYNC2 LOW_POWER (E2: whole session dropped; 5/26 units also trip E1) | — | 55.1 mJ (k = 0–256: 47.2, 51.8, 55.3, 57.7, 63.6) | 0 % of windows on time either way, so no policy result changes |
| Table 7 N60, oracles, threshold policies | 43.7 / 35.8 | unchanged (N60 0/26 tripped; the energy policies never leave N60) | |
| Table S10 FG-ASYNC k = 256 (`2026-10-24T13-22-36Z` job 07, 1/1 unit tripped) | — | 100.0 mJ (time integral, the paper's definition); 106.0 mJ as the mean of distinct readings | the plan's 106.0 is `S10-poco-costtable.csv` `mJAll`, written before the AS02 switch to the time integral; `ks_reanalysis` now gives 100.0 (`mJAllUnique` 106.0) |
| Table S10, other 14 cells | as printed | unchanged (0 units tripped) | |
| 11-29 M1 native k = 256, launch `2026-11-29T09-48-14Z` (1/1 tripped) | "E1 out" | 64.5 mJ (other two launches 63.2, 62.2) | matches the plan's 64.5 |
| 11-29 P2 launch `2026-11-29T10-08-48Z` (FrameTimeline; not in the M1 energy table) ASYNC2 k = 256 (1/1 tripped) | — | 80.7 mJ | this is the plan's "ASYNC2 k256 80.7": it belongs to P2, not to M1's three P1 launches |
| 11-29 M1 other cells; M3 sessions (0/26 tripped each) | as printed | unchanged (M3: N60 42.8, ASYNC2 65.3) | every M1 (P1) ASYNC2 k = 256 job has 0/1 units tripped (75.1, 76.0, 75.8 mJ) |
| 11-25 R2/R3 (Tables S4/S10 post-reset columns) | — | unchanged | burst rule tripped no unit (RESULTS_POCO_20261125.md) |

Small differences to the printed paper values (definition, not the rule): Table 6 LOW_POWER SERIAL 27.2–28.4 here vs
27.1–28.3 printed; Table S9 LOW_POWER [0.09–0.14] vs [0.08–0.15] printed. Every other "with the rule" cell above
reproduces the printed value.

## A. Short launches: whole-launch rule (Tables 5, 6, S9)

Three populations: (1) the paper's (rule + run.json `rejected`), (2) without the rule but keeping the manual
run.json rejections (the rule "only adds rejections"), (3) every launch. Where (1) = (2) the rule changes nothing.

| table | launch | rule verdict (energy_rule.py) | run.json rejected | mode/ASYNC job W | control W |
|---|---|---|---|---|---|
| copies only | 2026-09-19T04-57-14Z | ok | – | 1.174 | 1.146 |
| copies only | 2026-09-19T04-59-47Z | REJECT (E1 burst in 02-S2P2-r30p60-fg) | transient whole-device burst in the copies-ablation FG job:  | 1.635 | 1.183 |
| copies only | 2026-09-19T05-02-20Z | ok | – | 1.212 | 1.172 |
| copies only | 2026-09-19T05-10-33Z | ok | – | 1.179 | 1.176 |
| blend v1 | 2026-09-19T04-42-19Z | ok | – | 2.608 | 1.180 |
| blend v1 | 2026-09-19T04-44-52Z | ok | – | 2.581 | 1.143 |
| blend v1 | 2026-09-19T04-47-25Z | REJECT (E1 burst in 01-S2P2-r30p60-fg) | background contamination mid-repeat: another app was woken  | 3.404 | 1.714 |
| blend v1 | 2026-09-19T04-53-35Z | REJECT (E1 burst in 02-S2P2-r30p60) | unattributed whole-device step during the control job: 1.13  | 2.558 | 1.553 |
| blend v1 | 2026-09-19T05-06-53Z | ok | – | 2.536 | 1.180 |
| FUSION | 2026-10-03T11-31-20Z | ok | – | 3.019 | 1.159 |
| FUSION | 2026-10-03T11-34-07Z | ok | – | 2.995 | 1.165 |
| FUSION | 2026-10-03T11-36-53Z | ok | – | 2.982 | 1.284 |
| T6 LOW_POWER | 2026-10-04T17-49-11Z | REJECT (E1 burst in 03-S2P2-r30p60) | – | 1.203 | 1.484 |
| T6 LOW_POWER | 2026-10-04T17-58-46Z | ok | – | 1.224 | 1.155 |
| T6 LOW_POWER | 2026-10-16T06-05-26Z | ok | – | 1.289 | 1.224 |
| T6 LOW_POWER | 2026-10-16T06-14-56Z | REJECT (E1 burst in 02-S2P2-r30p60-fg; E1 burst in 03-S2P2-r30p60) | – | 2.186 | 1.306 |
| T6 LOW_POWER | 2026-10-16T06-19-34Z | ok | – | 1.293 | 1.159 |
| T6 SUSTAINED | 2026-10-04T17-54-11Z | ok | – | 2.550 | 1.146 |
| T6 SUSTAINED | 2026-10-04T18-03-48Z | ok | – | 2.481 | 1.185 |
| T6 SUSTAINED | 2026-10-16T06-10-20Z | ok | – | 2.536 | 1.292 |

### Table 5 (n · mode W · control W · mode − control; W median [range] over launches, pairs within launch)

| row | with the rule (paper) | without the rule (run.json rejections kept) | every launch |
|---|---|---|---|
| copies only | 3 · 1.179 [1.174–1.212] · 1.172 [1.146–1.176] · 0.029 [0.003–0.039] | 3 · 1.179 [1.174–1.212] · 1.172 [1.146–1.176] · 0.029 [0.003–0.039] | 4 · 1.195 [1.174–1.635] · 1.174 [1.146–1.183] · 0.034 [0.003–0.452] |
| blend v1 | 3 · 2.581 [2.536–2.608] · 1.180 [1.143–1.180] · 1.427 [1.355–1.438] | 3 · 2.581 [2.536–2.608] · 1.180 [1.143–1.180] · 1.427 [1.355–1.438] | 5 · 2.581 [2.536–3.404] · 1.180 [1.143–1.714] · 1.427 [1.006–1.690] |
| FUSION | 3 · 2.995 [2.982–3.019] · 1.165 [1.159–1.284] · 1.830 [1.698–1.860] | 3 · 2.995 [2.982–3.019] · 1.165 [1.159–1.284] · 1.830 [1.698–1.860] | 3 · 2.995 [2.982–3.019] · 1.165 [1.159–1.284] · 1.830 [1.698–1.860] |

### Table 6 (n · W · late · mJ/frame; ranges over launches)

| preference | pipeline | with the rule (paper) | without the rule (run.json rejections kept) | every launch |
|---|---|---|---|---|
| LOW_POWER | ASYNC | 3 · 1.32–1.43 · 158–410 · 22.3–23.8 | 5 · 1.32–1.43 · 152–410 · 22.3–23.8 | 5 · 1.32–1.43 · 152–410 · 22.3–23.8 |
| LOW_POWER | SERIAL | 3 · 1.22–1.29 · 1297–1510 · 27.2–28.4 | 5 · 1.20–2.19 · 282–1510 · 27.2–37.3 | 5 · 1.20–2.19 · 282–1510 · 27.2–37.3 |
| LOW_POWER | control | 3 · 1.16–1.22 · 0 · 19.3–20.4 | 5 · 1.16–1.48 · 0 · 19.3–24.7 | 5 · 1.16–1.48 · 0 · 19.3–24.7 |
| SUSTAINED | ASYNC | 3 · 2.49–2.62 · 0–1 · 41.6–43.6 | 3 · 2.49–2.62 · 0–1 · 41.6–43.6 | 3 · 2.49–2.62 · 0–1 · 41.6–43.6 |
| SUSTAINED | SERIAL | 3 · 2.48–2.55 · 0 · 41.4–42.5 | 3 · 2.48–2.55 · 0 · 41.4–42.5 | 3 · 2.48–2.55 · 0 · 41.4–42.5 |
| SUSTAINED | control | 3 · 1.15–1.29 · 0 · 19.1–21.5 | 3 · 1.15–1.29 · 0 · 19.1–21.5 | 3 · 1.15–1.29 · 0 · 19.1–21.5 |

### Table S9 (blend v1, SERIAL; preference and burst hint from run.json)

| launch | preference | burst hint | rule | run.json rejected | blend W | control W | blend − control |
|---|---|---|---|---|---|---|---|
| 2026-10-03T18-17-56Z | sustained | None | ok | – | 2.443 | 1.238 | +1.205 |
| 2026-10-03T18-21-26Z | lowpower | None | ok | – | 1.307 | 1.190 | +0.117 |
| 2026-10-03T18-25-15Z | fast | None | ok | – | 2.808 | 1.226 | +1.582 |
| 2026-10-03T18-28-44Z | lowpower | None | ok | – | 1.296 | 1.157 | +0.138 |
| 2026-10-03T18-32-32Z | fast | None | ok | – | 2.694 | 1.159 | +1.535 |
| 2026-10-03T18-36-02Z | sustained | None | ok | – | 2.518 | 1.193 | +1.325 |
| 2026-10-04T17-08-55Z | sustained | false | ok | – | 2.508 | 1.098 | +1.410 |
| 2026-10-04T17-15-11Z | sustained | true | ok | brightness 0.0039 (1/255) instead of the protocol 0.227 (sli | 2.553 | 1.374 | +1.179 |
| 2026-10-04T17-18-41Z | lowpower | true | ok | brightness 0.0039 (1/255) instead of 0.227, and a sync by another app | 2.422 | 1.905 | +0.517 |
| 2026-10-04T17-27-38Z | sustained | true | ok | – | 2.493 | 1.135 | +1.358 |
| 2026-10-04T17-31-09Z | lowpower | true | ok | – | 1.330 | 1.245 | +0.086 |
| 2026-10-04T17-35-03Z | sustained | false | ok | – | 2.458 | 1.181 | +1.277 |
| 2026-10-04T17-38-33Z | fast | true | REJECT (E2 level) | – | 2.710 | 1.176 | +1.535 |
| 2026-10-04T17-42-02Z | sustained | true | ok | – | 2.528 | 1.174 | +1.353 |
| 2026-10-04T17-45-32Z | sustained | false | REJECT (E1 burst in 02-S2P2-r30p60-fg) | – | 3.171 | 1.144 | +2.027 |

| Table S9 row (n · blend − control median [range]) | with the rule (paper) | without the rule (run.json rejections kept) | every launch |
|---|---|---|---|
| SUSTAINED_SPEED (default) | 4 · 1.34 [1.21–1.36] | 4 · 1.34 [1.21–1.36] | 5 · 1.32 [1.18–1.36] |
| SUSTAINED, burst off | 2 · 1.34 [1.28–1.41] | 3 · 1.41 [1.28–2.03] | 3 · 1.41 [1.28–2.03] |
| LOW_POWER | 3 · 0.12 [0.09–0.14] | 3 · 0.12 [0.09–0.14] | 4 · 0.13 [0.09–0.52] |
| FAST_SINGLE_ANSWER | 2 · 1.56 [1.53–1.58] | 3 · 1.53 [1.53–1.58] | 3 · 1.53 [1.53–1.58] |

## B. Long launches: per-unit rule (Table 7 sessions, Table S10, 2026-11-29 M1/M3)

### Table 7 sessions (2026-10-24), mJ per frame per content level k: all frames / kept frames (excluded s)

| session | units tripped | k = 0 | k = 64 | k = 128 | k = 192 | k = 256 | fixed-mode replay equivalent all / kept | whole session all / kept (ks_reanalysis) |
|---|---|---|---|---|---|---|---|---|
| N60 `2026-10-24T13-44-57Z` | 0/26 | 30.4 / 30.4 (0 s) | 36.1 / 36.1 (0 s) | 41.0 / 41.0 (0 s) | 49.2 / 49.2 (0 s) | 61.8 / 61.8 (0 s) | 43.7 / 43.7 | 43.7 / 43.7 |
| FG-ASYNC SUSTAINED `2026-10-24T14-14-08Z` | 6/26 | 65.9 / 65.1 (55 s) | 70.9 / 65.7 (120 s) | 72.1 / 72.3 (60 s) | 99.6 / 99.6 (0 s) | 109.8 / 104.3 (203 s) | 83.7 / 81.4 | 83.7 / 81.9 |
| FG-ASYNC LOW_POWER `2026-10-24T14-46-45Z` | 3/26 | 56.5 / 57.2 (105 s) | 60.2 / 58.4 (106 s) | 63.8 / 63.8 (0 s) | 71.2 / 69.6 (124 s) | 80.5 / 80.5 (0 s) | 66.4 / 65.9 | 66.4 / 66.5 |
| FG-ASYNC2 LOW_POWER `2026-10-24T15-38-00Z` | 5/26 | 47.2 / 47.5 (83 s) | 51.8 / 48.6 (241 s) | 55.3 / 55.3 (0 s) | 57.7 / 57.1 (93 s) | 63.6 / 63.6 (0 s) | 55.1 / 54.4 | 55.1 / 55.5 |

FG-ASYNC2 LOW_POWER (`2026-10-24T15-38-00Z`) is dropped whole by E2 (PRIMER level, `energy_rule.py --units` on the four sessions; `--no-power` in the replay command), so "with the rule" it has no energy at all; "without" = the all-frames column.
Kept per-k values equal the cost-table cells of `policy_replay.py table` (Table 7's replay input) to 0.1 mJ; the "fixed-mode replay equivalent" is their frame-weighted mean, which is what Table 7's fixed rows print (N60 43.7, FG-ASYNC SUSTAINED 81.4, FG-ASYNC LOW_POWER 65.9).

### Table S10 launch `2026-10-24T13-22-36Z` (per job; ks_reanalysis analyse())

| job | units tripped | mJ all | mJ kept | excluded s |
|---|---|---|---|---|
| 01-S2P2-E4-k64-r30p60-fgnet-async | 0/1 | 63.7 | 63.7 | 0 |
| 02-S2P2-E4-k64-r30p60-fgnet-async2 | 0/1 | 63.2 | 63.2 | 0 |
| 03-S2P2-E4-k64-r30p60-fgnet-n30 | 0/1 | 29.5 | 29.5 | 0 |
| 04-S2P2-E4-k128-r30p60-fgnet-async | 0/1 | 64.9 | 64.9 | 0 |
| 05-S2P2-E4-k128-r30p60-fgnet-async2 | 0/1 | 66.2 | 66.2 | 0 |
| 06-S2P2-E4-k128-r30p60-fgnet-n30 | 0/1 | 31.6 | 31.6 | 0 |
| 07-S2P2-E4-k256-r30p60-fgnet-async **(rule changes this cell)** | 1/1 | 100.0 | – (all excluded) | 103 |
| 08-S2P2-E4-k256-r30p60-fgnet-async2 | 0/1 | 79.4 | 79.4 | 0 |
| 09-S2P2-E4-k256-r30p60-fgnet-n30 | 0/1 | 38.9 | 38.9 | 0 |
| 10-S2P2-E4-k64 | 0/1 | 34.1 | 34.1 | 0 |
| 11-S2P2-E4-k64-r30p60-fgnet | 0/1 | 61.0 | 61.0 | 0 |
| 12-S2P2-E4-k128 | 0/1 | 40.7 | 40.7 | 0 |
| 13-S2P2-E4-k128-r30p60-fgnet | 0/1 | 65.9 | 65.9 | 0 |
| 14-S2P2-E4-k256 | 0/1 | 64.2 | 64.2 | 0 |
| 15-S2P2-E4-k256-r30p60-fgnet | 0/1 | 96.5 | 96.5 | 0 |

### 2026-11-29 M1 (P1, three launches; P2 = 10-08-48Z, FrameTimeline launch, not in the M1 table) and M3 (P3 sessions)

| launch | job | units tripped | mJ all | mJ kept |
|---|---|---|---|---|
| 2026-11-29T09-48-14Z | 01-S2P2-E4-k192 | 0/1 | 49.1 | 49.1 |
| 2026-11-29T09-48-14Z | 02-S2P2-E4-k192-r30p60-fgnet-async2 | 0/1 | 67.1 | 67.1 |
| 2026-11-29T09-48-14Z | 03-S2P2-E4-k256 **(rule changes this cell)** | 1/1 | 64.5 | – (all excluded) |
| 2026-11-29T09-48-14Z | 04-S2P2-E4-k256-r30p60-fgnet-async2 | 0/1 | 75.1 | 75.1 |
| 2026-11-29T09-54-56Z | 01-S2P2-E4-k192-r30p60-fgnet-async2 | 0/1 | 67.7 | 67.7 |
| 2026-11-29T09-54-56Z | 02-S2P2-E4-k256 | 0/1 | 63.2 | 63.2 |
| 2026-11-29T09-54-56Z | 03-S2P2-E4-k256-r30p60-fgnet-async2 | 0/1 | 76.0 | 76.0 |
| 2026-11-29T09-54-56Z | 04-S2P2-E4-k192 | 0/1 | 50.5 | 50.5 |
| 2026-11-29T10-01-52Z | 01-S2P2-E4-k256 | 0/1 | 62.2 | 62.2 |
| 2026-11-29T10-01-52Z | 02-S2P2-E4-k256-r30p60-fgnet-async2 | 0/1 | 75.8 | 75.8 |
| 2026-11-29T10-01-52Z | 03-S2P2-E4-k192 | 0/1 | 50.2 | 50.2 |
| 2026-11-29T10-01-52Z | 04-S2P2-E4-k192-r30p60-fgnet-async2 | 0/1 | 66.3 | 66.3 |
| 2026-11-29T10-08-48Z | 01-S2P2-E4-k256-r30p60-fgnet-async2 **(rule changes this cell)** | 1/1 | 80.7 | – (all excluded) |
| 2026-11-29T10-08-48Z | 02-S2P2-E4-k192 | 0/1 | 51.3 | 51.3 |
| 2026-11-29T10-08-48Z | 03-S2P2-E4-k192-r30p60-fgnet-async2 | 0/1 | 67.2 | 67.2 |
| 2026-11-29T10-08-48Z | 04-S2P2-E4-k256 | 0/1 | 62.2 | 62.2 |
| 2026-11-29T10-15-44Z (N60 session) | 01-S2P2-E4-sched256 | 0/26 | 42.8 | 42.8 |
| 2026-11-29T10-46-33Z (FG-ASYNC2 SUSTAINED session) | 01-S2P2-E4-sched256-r30p60-fgnet-async2 | 0/26 | 65.3 | 65.3 |
