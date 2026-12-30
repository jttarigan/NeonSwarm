# F03: GPU clock state vs temperature, POCO X6 Pro (every archived E4 job at k ≥ 64)

Serves the revision plan of 2026-12-01, item F03. Generated 2026-12-01 by `tools/clock_vs_temp.py --context --csv clock_vs_temp.csv`
(committed tool; std-lib + the local Perfetto `trace_processor`, read-only). Per-job values: `clock_vs_temp.csv`.
Sources: `results/android/NeonSwarmResults/<run>/<job>/{summary.json,frames.csv,config.json}`,
`results/android/NeonSwarmResults/<run>/host_thermal.csv` (dumpsys thermalservice, ~2 s), and the Perfetto gpufreq traces
`results/android/perfetto/gpufreq_<run>.pftrace` (same weighting as `tools/gpufreq_by_job.py`; the per-job shares agree with
each run's `gpufreq.txt`). Battery = frames.csv `battery_temp_c` (BatteryManager); "host BATTERY" and SKIN = host_thermal.csv.
Thermal status: frames.csv `thermal_state` (PowerManager) and the per-sensor status in host_thermal.csv.

## Summary for F03 (numbers from the tables below)

- **Population:** POCO, E4, k ≥ 64, 2026-10-17 … 2026-11-29: 122 jobs with a clock trace in 19 launches (the plan's 19:
  17 fixed-k launches + the two 11-29 M3 sessions, k ≥ 64 frames only), plus 5 untraced 10-24 launches (Table 7's four
  sessions and the switch run). Today's N03 (2026-12-01, 6 launches, 12 jobs) is reported separately.
- **Jobs at 740 MHz for ≥ 90 % of the job (59 jobs, 7 launches): battery 26.0–33.8 °C at the start, ≤ 34.2 °C max
  (host BATTERY sensor ≤ 34.7 °C); SKIN max 34.2–41.8 °C.**
- **Jobs with no 740 MHz (< 1 %) (51 jobs, 15 launches): battery 34.2–41.3 °C at the start, 34.7–45.5 °C max; SKIN max
  40.0–52.0 °C.** Ceiling 601 MHz in 49 of them; one native job reads 265 (0 clock events, 10-25 k = 192, the Table S4
  "trace artefact") and one 562 (10-17 k = 128, 0 events).
- **Partial (12 jobs)**: 10 are SERIAL or N30 jobs, which idle the GPU between frames and sit on lower steps at any
  temperature (they still touch 740); among the GPU-bound jobs (N60, ASYNC, ASYNC2) only the two jobs in which the clock
  fell are partial (battery 33.8–35.2 °C).
- **Launches where the clock fell mid-launch: 2026-10-21 (charger), 2026-10-24 (battery), 2026-11-29 (battery). At the
  last 740 MHz moment the host BATTERY sensor read 34.9 °C in all three (SKIN 42.2, 42.0, 42.5 °C).** Afterwards the
  ceiling was 601 MHz for the rest of the launch (194–790 s). The plan's "crossed 33.8–35.2 °C" is the frames.csv
  battery range of the falling jobs; the crossing itself is 34.9 °C on the host sensor.
- **Launches that held 740 MHz throughout:** 11-25 ×3 (1006–1011 s at 740 each; host BATTERY 32.5 / 33.4 / 34.3 °C
  at their last 740 moment, i.e. the third launch ended just below the crossing), 10-20 (charger, 529 s), and the six
  N03 launches of 12-01 (battery 25.0–29.6 °C).
- **Charger is not the cause by itself:** 10-20 and 10-21 ran on the charger and held 740 (battery 26.8–34.7 °C);
  the 10-25 charger launches (35.5–40.4 °C) and the 11-29 charger launch (40.1–41.5 °C) had a 601 ceiling.
- **Skin temperature overlaps** (≥ 90 % group max 41.8 °C vs no-740 group from 40.0 °C); battery separates the groups
  (no ≥ 90 %-740 job above 34.2 °C, no no-740 job starting below 34.2 °C).
- **Thermal status:** PowerManager `thermal_state` 0 in every job. **Exception the paper does not state:** in the 11-29
  M3 FG-ASYNC2 SUSTAINED session (`2026-11-29T10-46-33Z`) the host SKIN sensor reported status 3 (SEVERE) from 10:56:00Z,
  in 421 host samples (718 s of them inside the session's k ≥ 64 measure frames), at SKIN ≥ 50.0 °C; the GPU stayed at 601 MHz throughout that time. So
  "thermal status 0 in every launch" (RESULTS_POCO_20261129.md, Table S11 "Thermal max") holds for the PowerManager
  status only, not for the per-sensor thermalservice status.
- **What temperature does not explain (10-05, pre-reset, E0/E3 light content):** the one traced 10-05 launch
  (`2026-10-05T13-02-49Z`) ran SERIAL at the 265 MHz floor for 90 % (E0) and 87 % (E3, 732 late of 3602) of the job with
  the battery at 33.4 °C (host 32.6–33.8, SKIN ≤ 39.8 °C), below the ~34–35 °C crossing. **Correction to the plan:** the
  traced floor case is at 33.4 °C, not 27–30 °C. Table 3's ×3 launches of that morning (`06-52-07Z`, `06-57-02Z`,
  `07-01-59Z`; E3 SERIAL 746 / 776 / 759 late) ran at battery 28.5–31.2 °C (E3 SERIAL jobs, start to max) but have **no
  clock trace**, so "265 MHz at 27–30 °C" cannot be stated from the logs; "the same late counts at 28.5–31.2 °C, clock
  untraced" can. Note these are light-load jobs where the governor picks low steps anyway (post-reset 11-25 R1 SERIAL E3
  ran at 443–463 MHz p50, RESULTS_POCO_20261125.md), so this is a governor-state difference, not a cap.
- **Low-event jobs:** native jobs at a steady clock log 0–3 clock events; where such a job shows a 265 MHz part (11-29
  09-48 k192: 27 %; 12-01 N03 native k192: 26 %, 34 %; 10-25 08-00 k256: 92 %), the GPU ms p50 inside and outside that
  part are equal (ratio 1.00), so the 265 MHz reading is a trace artefact; the "740 % excl. floor artefact" column
  removes it. The 10-25 08-10 k192 native job (100 % at 265, 0 events) cannot be checked this way.

## Per job (tool output)

| sitting | run | job | k | mode | 740 % | 601 % | 265 % | 740 % excl. floor artefact | ceiling MHz | events | late / n | battery start / max °C | host BATTERY start / max | SKIN start / max | thermal status frames / host |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T06-52-07Z | 01-S2P2-r30p60-fgnet | 0 | FG-SERIAL | no trace | | | | | | 147 / 3602 | 27.1 / 28.5 | 27.9 / 28.5 | 32.5 / 34.9 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T06-52-07Z | 02-S2P2-r30p60-fgnet-async | 0 | FG-ASYNC | no trace | | | | | | 9 / 3602 | 28.5 / 28.5 | 28.5 / 29.1 | 34.8 / 37.0 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T06-52-07Z | 03-S2P2-E3-r30p60-fgnet | 0 | FG-SERIAL | no trace | | | | | | 746 / 3602 | 28.5 / 29.8 | 29.1 / 29.8 | 36.1 / 37.0 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T06-52-07Z | 04-S2P2-E3-r30p60-fgnet-async | 0 | FG-ASYNC | no trace | | | | | | 354 / 3602 | 29.8 / 29.8 | 29.8 / 30.3 | 36.9 / 37.4 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T06-57-02Z | 01-S2P2-r30p60-fgnet-async | 0 | FG-ASYNC | no trace | | | | | | 10 / 3602 | 30.5 / 30.5 | 30.5 / 30.7 | 35.5 / 37.2 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T06-57-02Z | 02-S2P2-E3-r30p60-fgnet | 0 | FG-SERIAL | no trace | | | | | | 776 / 3602 | 30.5 / 31.2 | 30.7 / 31.2 | 37.4 / 37.7 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T06-57-02Z | 03-S2P2-E3-r30p60-fgnet-async | 0 | FG-ASYNC | no trace | | | | | | 340 / 3602 | 31.2 / 31.2 | 31.2 / 31.5 | 37.6 / 39.5 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T06-57-02Z | 04-S2P2-r30p60-fgnet | 0 | FG-SERIAL | no trace | | | | | | 155 / 3602 | 31.2 / 31.2 | 31.5 / 32.0 | 38.7 / 39.6 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T07-01-59Z | 01-S2P2-E3-r30p60-fgnet | 0 | FG-SERIAL | no trace | | | | | | 759 / 3602 | 31.2 / 31.2 | 32.1 / 32.2 | 36.9 / 38.7 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T07-01-59Z | 02-S2P2-E3-r30p60-fgnet-async | 0 | FG-ASYNC | no trace | | | | | | 368 / 3602 | 31.2 / 32.5 | 32.2 / 32.5 | 38.9 / 39.8 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T07-01-59Z | 03-S2P2-r30p60-fgnet | 0 | FG-SERIAL | no trace | | | | | | 211 / 3602 | 32.5 / 32.5 | 32.5 / 32.8 | 39.8 / 40.8 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T07-01-59Z | 04-S2P2-r30p60-fgnet-async | 0 | FG-ASYNC | no trace | | | | | | 9 / 3602 | 32.5 / 32.5 | 33.0 / 33.3 | 40.9 / 40.9 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T12-52-33Z | 01-S2P2-r30p60-fgnet | 0 | FG-SERIAL | no trace | | | | | | 195 / 3602 | 31.4 / 32.8 | 32.6 / 33.0 | 37.5 / 39.7 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T12-52-33Z | 02-S2P2-r30p60-fgnet-async | 0 | FG-ASYNC | no trace | | | | | | 8 / 3602 | 32.8 / 32.8 | 33.0 / 33.5 | 39.7 / 40.0 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T12-52-33Z | 03-S2P2-E3-r30p60-fgnet | 0 | FG-SERIAL | no trace | | | | | | 809 / 3602 | 32.8 / 33.9 | 33.5 / 33.9 | 39.9 / 40.2 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T12-52-33Z | 04-S2P2-E3-r30p60-fgnet-async | 0 | FG-ASYNC | no trace | | | | | | 364 / 3602 | 33.9 / 33.9 | 34.1 / 34.4 | 40.2 / 40.8 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T13-02-49Z | 01-S2P2-r30p60-fgnet | 0 | FG-SERIAL | 0 | 2 | 90 | 0 | 601 | 2030 | 127 / 3602 | 33.4 / 33.4 | 32.6 / 32.9 | 36.2 / 39.1 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T13-02-49Z | 02-S2P2-r30p60-fgnet-async | 0 | FG-ASYNC | 0 | 0 | 5 | 0 | 324 | 1790 | 16 / 3602 | 33.4 / 33.4 | 32.9 / 33.4 | 39.1 / 40.1 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T13-02-49Z | 03-S2P2-E3-r30p60-fgnet | 0 | FG-SERIAL | 3 | 1 | 87 | 3 | 740 | 2553 | 732 / 3602 | 33.4 / 33.4 | 33.4 / 33.8 | 39.6 / 39.8 | 0 / 0 |
| 2026-10-05 pre-reset, battery [context] | 2026-10-05T13-02-49Z | 04-S2P2-E3-r30p60-fgnet-async | 0 | FG-ASYNC | 0 | 0 | 2 | 0 | 463 | 1480 | 344 / 3602 | 33.4 / 34.0 | 33.9 / 34.0 | 39.8 / 40.4 | 0 / 0 |
| 2026-10-17 pre-reset, battery | 2026-10-17T13-47-51Z | 04-S2P2-native-E4-k64 | 64 | N60 | 0 | 10 | 0 | 0 | 601 | 3 | 3601 / 3602 | 34.8 / 34.8 | 35.2 / 35.6 | 40.8 / 40.8 | 0 / 0 |
| 2026-10-17 pre-reset, battery | 2026-10-17T13-47-51Z | 05-S2P2-native-E4-k128 | 128 | N60 | 0 | 0 | 0 | 0 | 562 | 0 | 3602 / 3602 | 35.7 / 36.1 | 35.7 / 36.1 | 40.6 / 40.6 | 0 / 0 |
| 2026-10-18 pre-reset, battery | 2026-10-18T17-15-01Z | 03-S2P2-E4-k64 | 64 | N60 | 0 | 77 | 0 | 0 | 601 | 1199 | 0 / 3602 | 35.4 / 35.4 | 35.4 / 35.4 | 41.1 / 41.1 | 0 / 0 |
| 2026-10-18 pre-reset, battery | 2026-10-18T17-15-01Z | 04-S2P2-E4-k64-r30p60-fgnet | 64 | FG-SERIAL | 0 | 52 | 20 | 0 | 601 | 1969 | 597 / 3602 | 35.4 / 35.4 | 35.3 / 35.4 | 40.0 / 42.1 | 0 / 0 |
| 2026-10-18 pre-reset, battery | 2026-10-18T17-15-01Z | 05-S2P2-E4-k128 | 128 | N60 | 0 | 2 | 0 | 0 | 601 | 1 | 0 / 3602 | 35.3 / 35.3 | 35.4 / 35.5 | 41.8 / 41.8 | 0 / 0 |
| 2026-10-18 pre-reset, battery | 2026-10-18T17-15-01Z | 06-S2P2-E4-k128-r30p60-fgnet | 128 | FG-SERIAL | 0 | 25 | 72 | 0 | 601 | 2640 | 1795 / 3602 | 35.3 / 35.7 | 35.5 / 35.7 | 40.6 / 42.2 | 0 / 0 |
| 2026-10-18 pre-reset, battery | 2026-10-18T17-15-01Z | 07-S2P2-E4-k256 | 256 | N60 | 0 | 72 | 0 | 0 | 601 | 2 | 3472 / 3602 | 35.7 / 35.7 | 35.7 / 35.8 | 41.3 / 41.3 | 0 / 0 |
| 2026-10-18 pre-reset, battery | 2026-10-18T17-15-01Z | 08-S2P2-E4-k256-r30p60-fgnet | 256 | FG-SERIAL | 0 | 11 | 86 | 0 | 601 | 3022 | 1801 / 3602 | 35.7 / 35.8 | 35.7 / 35.9 | 40.7 / 42.0 | 0 / 0 |
| 2026-10-18 pre-reset, battery | 2026-10-18T17-15-01Z | 09-S2P2-E4-k512 | 512 | N60 | 0 | 1 | 0 | 0 | 601 | 1 | 3602 / 3602 | 35.8 / 35.8 | 35.9 / 36.0 | 40.9 / 40.9 | 0 / 0 |
| 2026-10-18 pre-reset, battery | 2026-10-18T17-15-01Z | 10-S2P2-E4-k512-r30p60-fgnet | 512 | FG-SERIAL | 0 | 9 | 88 | 0 | 601 | 2857 | 1801 / 3602 | 35.8 / 36.2 | 35.8 / 36.3 | 40.8 / 43.6 | 0 / 0 |
| 2026-10-20 pre-reset, charger | 2026-10-20T06-30-18Z | 01-S2P2-E4-k64-r30p60-fgnet-async | 64 | FG-ASYNC | 100 | 0 | 0 | 100 | 740 | 1248 | 3 / 3602 | 26.8 / 26.8 | 26.9 / 27.2 | 31.9 / 35.7 | 0 / 0 |
| 2026-10-20 pre-reset, charger | 2026-10-20T06-30-18Z | 02-S2P2-E4-k64-r30p60-fgnet-async2 | 64 | FG-ASYNC2 | 95 | 0 | 0 | 95 | 740 | 760 | 0 / 3602 | 26.8 / 28.1 | 27.7 / 28.5 | 35.4 / 36.9 | 0 / 0 |
| 2026-10-20 pre-reset, charger | 2026-10-20T06-30-18Z | 03-S2P2-E4-k64-r30p60-fgnet-n30 | 64 | N30 | 36 | 15 | 0 | 36 | 740 | 1552 | 0 / 3602 | 28.1 / 28.8 | 28.5 / 28.9 | 36.3 / 36.3 | 0 / 0 |
| 2026-10-20 pre-reset, charger | 2026-10-20T06-30-18Z | 04-S2P2-E4-k128-r30p60-fgnet-async | 128 | FG-ASYNC | 100 | 0 | 0 | 100 | 740 | 1030 | 271 / 3602 | 28.8 / 28.8 | 28.9 / 29.3 | 34.4 / 37.3 | 0 / 0 |
| 2026-10-20 pre-reset, charger | 2026-10-20T06-30-18Z | 05-S2P2-E4-k128-r30p60-fgnet-async2 | 128 | FG-ASYNC2 | 99 | 0 | 0 | 99 | 740 | 729 | 0 / 3602 | 28.8 / 29.7 | 29.3 / 30.0 | 37.3 / 38.1 | 0 / 0 |
| 2026-10-20 pre-reset, charger | 2026-10-20T06-30-18Z | 06-S2P2-E4-k128-r30p60-fgnet-n30 | 128 | N30 | 100 | 0 | 0 | 100 | 740 | 719 | 0 / 3602 | 29.7 / 29.7 | 30.0 / 30.3 | 37.7 / 37.7 | 0 / 0 |
| 2026-10-20 pre-reset, charger | 2026-10-20T06-30-18Z | 07-S2P2-E4-k256-r30p60-fgnet-async | 256 | FG-ASYNC | 100 | 0 | 0 | 100 | 740 | 1354 | 1801 / 3602 | 29.7 / 30.8 | 30.3 / 30.8 | 35.7 / 38.4 | 0 / 0 |
| 2026-10-20 pre-reset, charger | 2026-10-20T06-30-18Z | 08-S2P2-E4-k256-r30p60-fgnet-async2 | 256 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 58 | 110 / 3602 | 30.8 / 30.8 | 30.8 / 31.3 | 38.3 / 40.3 | 0 / 0 |
| 2026-10-20 pre-reset, charger | 2026-10-20T06-30-18Z | 09-S2P2-E4-k256-r30p60-fgnet-n30 | 256 | N30 | 100 | 0 | 0 | 100 | 740 | 666 | 0 / 3602 | 30.8 / 31.8 | 31.7 / 31.8 | 39.6 / 39.6 | 0 / 0 |
| 2026-10-21 pre-reset, charger | 2026-10-21T08-42-33Z | 01-S2P2-E4-k64 | 64 | N60 | 100 | 0 | 0 | 100 | 740 | 959 | 0 / 3602 | 33.6 / 33.6 | 33.6 / 33.8 | 38.6 / 38.9 | 0 / 0 |
| 2026-10-21 pre-reset, charger | 2026-10-21T08-42-33Z | 02-S2P2-E4-k64-r30p60-fgnet | 64 | FG-SERIAL | 20 | 0 | 0 | 20 | 740 | 3763 | 8 / 3602 | 33.6 / 33.6 | 33.8 / 34.3 | 39.2 / 42.1 | 0 / 0 |
| 2026-10-21 pre-reset, charger | 2026-10-21T08-42-33Z | 03-S2P2-E4-k128 | 128 | N60 | 100 | 0 | 0 | 100 | 740 | 154 | 0 / 3602 | 33.6 / 33.6 | 34.3 / 34.7 | 41.3 / 41.3 | 0 / 0 |
| 2026-10-21 pre-reset, charger | 2026-10-21T08-42-33Z | 04-S2P2-E4-k128-r30p60-fgnet | 128 | FG-SERIAL | 23 | 77 | 0 | 23 | 740 | 658 | 1456 / 3602 | 34.7 / 34.7 | 34.7 / 35.2 | 40.9 / 42.9 | 0 / 0 |
| 2026-10-21 pre-reset, charger | 2026-10-21T08-42-33Z | 05-S2P2-E4-k256 | 256 | N60 | 0 | 100 | 0 | 0 | 601 | 0 | 2962 / 3602 | 34.7 / 34.7 | 35.2 / 35.6 | 42.1 / 42.1 | 0 / 0 |
| 2026-10-21 pre-reset, charger | 2026-10-21T08-42-33Z | 06-S2P2-E4-k256-r30p60-fgnet | 256 | FG-SERIAL | 0 | 99 | 0 | 0 | 601 | 1279 | 1801 / 3602 | 34.7 / 35.9 | 35.6 / 36.1 | 41.1 / 43.0 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-22-36Z | 01-S2P2-E4-k64-r30p60-fgnet-async | 64 | FG-ASYNC | 100 | 0 | 0 | 100 | 740 | 1419 | 6 / 3602 | 33.4 / 33.8 | 33.2 / 33.8 | 38.6 / 40.7 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-22-36Z | 02-S2P2-E4-k64-r30p60-fgnet-async2 | 64 | FG-ASYNC2 | 99 | 0 | 0 | 99 | 740 | 858 | 0 / 3602 | 33.8 / 33.8 | 33.8 / 34.4 | 40.8 / 41.6 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-22-36Z | 03-S2P2-E4-k64-r30p60-fgnet-n30 | 64 | N30 | 37 | 15 | 0 | 37 | 740 | 1512 | 0 / 3602 | 33.8 / 33.8 | 34.4 / 34.6 | 41.5 / 41.5 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-22-36Z | 04-S2P2-E4-k128-r30p60-fgnet-async | 128 | FG-ASYNC | 100 | 0 | 0 | 100 | 740 | 1020 | 453 / 3602 | 33.8 / 33.8 | 34.5 / 34.6 | 38.4 / 41.8 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-22-36Z | 05-S2P2-E4-k128-r30p60-fgnet-async2 | 128 | FG-ASYNC2 | 13 | 87 | 0 | 13 | 740 | 463 | 1 / 3602 | 33.8 / 35.2 | 34.6 / 35.2 | 41.8 / 42.6 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-22-36Z | 06-S2P2-E4-k128-r30p60-fgnet-n30 | 128 | N30 | 0 | 100 | 0 | 0 | 601 | 723 | 0 / 3602 | 35.2 / 35.2 | 35.2 / 35.4 | 41.8 / 41.8 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-22-36Z | 07-S2P2-E4-k256-r30p60-fgnet-async | 256 | FG-ASYNC | 0 | 99 | 0 | 0 | 601 | 1453 | 1801 / 3602 | 35.2 / 35.3 | 35.2 / 35.5 | 40.0 / 42.8 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-22-36Z | 08-S2P2-E4-k256-r30p60-fgnet-async2 | 256 | FG-ASYNC2 | 0 | 100 | 0 | 0 | 601 | 427 | 1118 / 3602 | 35.3 / 36.0 | 35.5 / 36.0 | 42.4 / 43.1 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-22-36Z | 09-S2P2-E4-k256-r30p60-fgnet-n30 | 256 | N30 | 0 | 100 | 0 | 0 | 601 | 167 | 0 / 3602 | 36.0 / 36.0 | 36.0 / 36.1 | 42.8 / 42.8 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-22-36Z | 10-S2P2-E4-k64 | 64 | N60 | 0 | 100 | 0 | 0 | 601 | 664 | 1 / 3602 | 36.0 / 36.0 | 36.0 / 36.0 | 40.0 / 40.0 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-22-36Z | 11-S2P2-E4-k64-r30p60-fgnet | 64 | FG-SERIAL | 0 | 100 | 0 | 0 | 601 | 1128 | 52 / 3602 | 36.0 / 36.0 | 35.6 / 35.7 | 40.3 / 42.4 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-22-36Z | 12-S2P2-E4-k128 | 128 | N60 | 0 | 100 | 0 | 0 | 601 | 1 | 0 / 3602 | 35.7 / 35.7 | 35.7 / 35.8 | 42.1 / 42.1 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-22-36Z | 13-S2P2-E4-k128-r30p60-fgnet | 128 | FG-SERIAL | 0 | 100 | 0 | 0 | 601 | 748 | 1788 / 3602 | 35.7 / 35.7 | 35.8 / 35.9 | 41.0 / 42.8 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-22-36Z | 14-S2P2-E4-k256 | 256 | N60 | 0 | 100 | 0 | 0 | 601 | 0 | 3469 / 3602 | 35.7 / 36.0 | 36.0 / 36.0 | 41.6 / 41.6 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-22-36Z | 15-S2P2-E4-k256-r30p60-fgnet | 256 | FG-SERIAL | 0 | 99 | 0 | 0 | 601 | 1380 | 1801 / 3602 | 36.0 / 36.0 | 35.8 / 36.0 | 41.0 / 42.2 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T13-44-57Z | 01-S2P2-E4-sched256 | sched 64-256 | N60 | no trace | | | | | | 6299 / 72000 | 34.5 / 34.5 | 34.2 / 34.3 | 37.5 / 38.7 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T14-14-08Z | 01-S2P2-E4-sched256-r30p60-fgnet-async | sched 64-256 | FG-ASYNC | no trace | | | | | | 26035 / 72000 | 33.6 / 37.8 | 33.3 / 37.8 | 40.7 / 45.9 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T14-46-45Z | 01-S2P2-E4-sched256-r30p60-fgnet-async | sched 64-256 | FG-ASYNC | no trace | | | | | | 36000 / 72000 | 35.7 / 35.7 | 35.5 / 35.5 | 38.3 / 38.6 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T15-38-00Z | 01-S2P2-E4-sched256-r30p60-fgnet-async2 | sched 64-256 | FG-ASYNC2 | no trace | | | | | | 35112 / 72000 | 33.0 / 33.9 | 33.1 / 33.9 | 38.1 / 39.1 | 0 / 0 |
| 2026-10-24 pre-reset, battery | 2026-10-24T16-16-29Z | 01-S2P2-E4-k128-switch-r30p60-fgnet-async | 128 | FG-ASYNC | no trace | | | | | | 1185 / 18002 | 33.4 / 34.2 | 33.2 / 34.6 | 36.9 / 40.8 | 0 / 0 |
| 2026-10-25 pre-reset, charger | 2026-10-25T08-00-43Z | 01-S2P2-E4-k256 | 256 | N60 | 0 | 8 | 92 | 0 (ratio 1.00) | 601 | 3 | 3290 / 3602 | 35.5 / 35.5 | 35.5 / 36.4 | 40.2 / 42.4 | 0 / 0 |
| 2026-10-25 pre-reset, charger | 2026-10-25T08-00-43Z | 02-S2P2-E4-k256-r30p60-fgnet-async2 | 256 | FG-ASYNC2 | 0 | 100 | 0 | 0 | 601 | 90 | 1141 / 3602 | 35.5 / 36.8 | 36.4 / 37.3 | 43.1 / 45.9 | 0 / 0 |
| 2026-10-25 pre-reset, charger | 2026-10-25T08-04-03Z | 01-S2P2-E4-k256-r30p60-fgnet-async2 | 256 | FG-ASYNC2 | 0 | 100 | 0 | 0 | 601 | 96 | 1125 / 3602 | 36.8 / 38.4 | 37.7 / 38.4 | 44.5 / 47.4 | 0 / 0 |
| 2026-10-25 pre-reset, charger | 2026-10-25T08-04-03Z | 02-S2P2-E4-k256 | 256 | N60 | 0 | 100 | 0 | 0 | 601 | 1 | 3278 / 3602 | 38.4 / 38.4 | 38.9 / 39.3 | 46.4 / 46.4 | 0 / 0 |
| 2026-10-25 pre-reset, charger | 2026-10-25T08-07-23Z | 01-S2P2-E4-k256 | 256 | N60 | 0 | 97 | 3 | 0 | 601 | 2 | 3179 / 3602 | 38.4 / 39.4 | 39.4 / 39.6 | 44.4 / 45.1 | 0 / 0 |
| 2026-10-25 pre-reset, charger | 2026-10-25T08-07-23Z | 02-S2P2-E4-k256-r30p60-fgnet-async2 | 256 | FG-ASYNC2 | 0 | 100 | 0 | 0 | 601 | 320 | 1138 / 3602 | 39.4 / 39.4 | 39.6 / 39.9 | 45.3 / 47.6 | 0 / 0 |
| 2026-10-25 pre-reset, charger | 2026-10-25T08-10-55Z | 01-S2P2-E4-k192 | 192 | N60 | 0 | 0 | 100 | 0 | 265 | 0 | 6 / 3602 | 39.4 / 39.4 | 40.2 / 40.4 | 45.0 / 45.4 | 0 / 0 |
| 2026-10-25 pre-reset, charger | 2026-10-25T08-10-55Z | 02-S2P2-E4-k192-r30p60-fgnet | 192 | FG-SERIAL | 0 | 99 | 0 | 0 | 601 | 1304 | 1801 / 3602 | 39.4 / 40.4 | 40.4 / 40.6 | 46.0 / 47.2 | 0 / 0 |
| 2026-10-25 pre-reset, charger | 2026-10-25T08-10-55Z | 03-S2P2-E4-k192-r30p60-fgnet-async2 | 192 | FG-ASYNC2 | 0 | 100 | 0 | 0 | 601 | 199 | 410 / 3602 | 40.4 / 40.4 | 40.6 / 41.0 | 47.4 / 48.8 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 01-S2P2-E4-k64-r30p60-fgnet-async | 64 | FG-ASYNC | 99 | 0 | 0 | 99 | 740 | 1190 | 3 / 3602 | 26.0 / 26.5 | 26.3 / 27.0 | 30.2 / 34.2 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 02-S2P2-E4-k64-r30p60-fgnet-async2 | 64 | FG-ASYNC2 | 99 | 0 | 0 | 99 | 740 | 745 | 0 / 3602 | 26.5 / 28.0 | 27.0 / 28.0 | 34.4 / 35.3 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 03-S2P2-E4-k64-r30p60-fgnet-n30 | 64 | N30 | 29 | 12 | 0 | 29 | 740 | 1685 | 0 / 3602 | 28.0 / 28.0 | 28.0 / 28.3 | 35.0 / 35.0 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 04-S2P2-E4-k128-r30p60-fgnet-async | 128 | FG-ASYNC | 99 | 0 | 0 | 99 | 740 | 1063 | 213 / 3602 | 28.0 / 28.3 | 28.3 / 28.6 | 32.7 / 36.0 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 05-S2P2-E4-k128-r30p60-fgnet-async2 | 128 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 723 | 0 / 3602 | 28.3 / 29.4 | 28.6 / 29.4 | 36.0 / 37.0 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 06-S2P2-E4-k128-r30p60-fgnet-n30 | 128 | N30 | 100 | 0 | 0 | 100 | 740 | 723 | 0 / 3602 | 29.4 / 29.7 | 29.4 / 29.7 | 36.7 / 36.7 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 07-S2P2-E4-k256-r30p60-fgnet-async | 256 | FG-ASYNC | 100 | 0 | 0 | 100 | 740 | 1400 | 1801 / 3602 | 29.7 / 30.0 | 29.7 / 30.0 | 34.6 / 36.9 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 08-S2P2-E4-k256-r30p60-fgnet-async2 | 256 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 58 | 33 / 3602 | 30.0 / 30.6 | 30.3 / 30.9 | 37.2 / 38.7 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 09-S2P2-E4-k256-r30p60-fgnet-n30 | 256 | N30 | 100 | 0 | 0 | 100 | 740 | 580 | 0 / 3602 | 30.6 / 30.6 | 30.9 / 31.1 | 38.2 / 38.2 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 10-S2P2-E4-k64 | 64 | N60 | 100 | 0 | 0 | 100 | 740 | 973 | 0 / 3602 | 30.6 / 30.6 | 31.1 / 31.1 | 35.4 / 35.4 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 11-S2P2-E4-k64-r30p60-fgnet | 64 | FG-SERIAL | 12 | 0 | 0 | 12 | 740 | 3177 | 4 / 3602 | 30.6 / 31.1 | 30.9 / 31.1 | 35.7 / 38.0 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 12-S2P2-E4-k128 | 128 | N60 | 100 | 0 | 0 | 100 | 740 | 193 | 0 / 3602 | 31.1 / 31.1 | 31.1 / 31.3 | 37.8 / 37.8 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 13-S2P2-E4-k128-r30p60-fgnet | 128 | FG-SERIAL | 100 | 0 | 0 | 100 | 740 | 885 | 412 / 3602 | 31.1 / 31.1 | 31.3 / 31.4 | 36.1 / 38.6 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 14-S2P2-E4-k256 | 256 | N60 | 100 | 0 | 0 | 100 | 740 | 1 | 44 / 3602 | 31.1 / 31.7 | 31.4 / 31.7 | 38.1 / 38.1 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 15-S2P2-E4-k256-r30p60-fgnet | 256 | FG-SERIAL | 100 | 0 | 0 | 100 | 740 | 1214 | 1801 / 3602 | 31.7 / 31.7 | 31.7 / 32.0 | 37.2 / 38.6 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 16-S2P2-E4-k192 | 192 | N60 | 100 | 0 | 0 | 100 | 740 | 2 | 3 / 3602 | 31.7 / 32.2 | 32.0 / 32.2 | 38.6 / 38.6 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T07-55-37Z | 17-S2P2-E4-k192-r30p60-fgnet-async2 | 192 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 212 | 0 / 3602 | 32.2 / 32.2 | 32.1 / 32.5 | 37.7 / 39.8 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 01-S2P2-E4-k64-r30p60-fgnet-async2 | 64 | FG-ASYNC2 | 99 | 0 | 0 | 99 | 740 | 748 | 0 / 3602 | 31.9 / 31.9 | 31.3 / 31.4 | 34.3 / 38.0 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 02-S2P2-E4-k64-r30p60-fgnet-n30 | 64 | N30 | 34 | 12 | 0 | 34 | 740 | 1679 | 0 / 3602 | 31.9 / 31.9 | 31.4 / 31.6 | 37.7 / 37.7 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 03-S2P2-E4-k128-r30p60-fgnet-async | 128 | FG-ASYNC | 100 | 0 | 0 | 100 | 740 | 1035 | 245 / 3602 | 31.9 / 31.9 | 31.5 / 31.6 | 35.6 / 38.7 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 04-S2P2-E4-k128-r30p60-fgnet-async2 | 128 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 726 | 0 / 3602 | 31.6 / 31.6 | 31.6 / 32.1 | 38.7 / 39.3 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 05-S2P2-E4-k128-r30p60-fgnet-n30 | 128 | N30 | 100 | 0 | 0 | 100 | 740 | 723 | 0 / 3602 | 31.6 / 31.6 | 32.1 / 32.3 | 38.9 / 38.9 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 06-S2P2-E4-k256-r30p60-fgnet-async | 256 | FG-ASYNC | 99 | 0 | 0 | 99 | 740 | 1411 | 1801 / 3602 | 31.6 / 32.0 | 32.2 / 32.2 | 36.9 / 38.7 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 07-S2P2-E4-k256-r30p60-fgnet-async2 | 256 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 72 | 118 / 3602 | 32.0 / 32.8 | 32.2 / 32.8 | 38.8 / 40.2 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 08-S2P2-E4-k256-r30p60-fgnet-n30 | 256 | N30 | 100 | 0 | 0 | 100 | 740 | 541 | 0 / 3602 | 32.8 / 32.8 | 32.8 / 32.8 | 39.9 / 39.9 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 09-S2P2-E4-k64 | 64 | N60 | 100 | 0 | 0 | 100 | 740 | 973 | 0 / 3602 | 32.8 / 32.8 | 32.7 / 32.7 | 36.9 / 36.9 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 10-S2P2-E4-k64-r30p60-fgnet | 64 | FG-SERIAL | 11 | 0 | 0 | 11 | 740 | 3003 | 5 / 3602 | 32.8 / 32.8 | 32.3 / 32.4 | 37.0 / 39.2 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 11-S2P2-E4-k128 | 128 | N60 | 100 | 0 | 0 | 100 | 740 | 175 | 0 / 3602 | 32.8 / 32.8 | 32.4 / 32.6 | 39.0 / 39.0 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 12-S2P2-E4-k128-r30p60-fgnet | 128 | FG-SERIAL | 100 | 0 | 0 | 100 | 740 | 843 | 379 / 3602 | 32.6 / 32.6 | 32.5 / 32.6 | 37.4 / 39.7 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 13-S2P2-E4-k256 | 256 | N60 | 100 | 0 | 0 | 100 | 740 | 1 | 48 / 3602 | 32.6 / 32.8 | 32.6 / 32.8 | 39.1 / 39.1 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 14-S2P2-E4-k256-r30p60-fgnet | 256 | FG-SERIAL | 100 | 0 | 0 | 100 | 740 | 1208 | 1801 / 3602 | 32.8 / 32.8 | 32.7 / 32.9 | 37.9 / 39.4 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 15-S2P2-E4-k192 | 192 | N60 | 100 | 0 | 0 | 100 | 740 | 0 | 2 / 3602 | 32.8 / 32.9 | 32.9 / 33.0 | 38.9 / 38.9 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 16-S2P2-E4-k192-r30p60-fgnet-async2 | 192 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 224 | 0 / 3602 | 32.9 / 32.9 | 32.9 / 33.0 | 38.2 / 40.2 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-18-08Z | 17-S2P2-E4-k64-r30p60-fgnet-async | 64 | FG-ASYNC | 99 | 0 | 0 | 99 | 740 | 1354 | 5 / 3602 | 32.9 / 33.4 | 33.2 / 33.4 | 40.3 / 40.3 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 01-S2P2-E4-k64-r30p60-fgnet-n30 | 64 | N30 | 35 | 15 | 0 | 35 | 740 | 1502 | 0 / 3602 | 32.6 / 32.6 | 32.2 / 32.2 | 35.1 / 35.1 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 02-S2P2-E4-k128-r30p60-fgnet-async | 128 | FG-ASYNC | 100 | 0 | 0 | 100 | 740 | 1045 | 228 / 3602 | 32.6 / 32.6 | 31.8 / 32.0 | 36.0 / 38.8 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 03-S2P2-E4-k128-r30p60-fgnet-async2 | 128 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 729 | 0 / 3602 | 31.8 / 32.2 | 32.0 / 32.4 | 38.8 / 39.6 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 04-S2P2-E4-k128-r30p60-fgnet-n30 | 128 | N30 | 100 | 0 | 0 | 100 | 740 | 718 | 0 / 3602 | 32.2 / 32.6 | 32.4 / 32.6 | 38.9 / 38.9 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 05-S2P2-E4-k256-r30p60-fgnet-async | 256 | FG-ASYNC | 99 | 0 | 0 | 99 | 740 | 1386 | 1801 / 3602 | 32.6 / 32.6 | 32.5 / 32.6 | 37.3 / 39.1 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 06-S2P2-E4-k256-r30p60-fgnet-async2 | 256 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 64 | 101 / 3602 | 32.4 / 32.4 | 32.6 / 32.9 | 39.2 / 40.5 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 07-S2P2-E4-k256-r30p60-fgnet-n30 | 256 | N30 | 100 | 0 | 0 | 100 | 740 | 660 | 1 / 3602 | 32.4 / 33.1 | 32.9 / 33.2 | 40.5 / 40.5 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 08-S2P2-E4-k64 | 64 | N60 | 100 | 0 | 0 | 100 | 740 | 955 | 0 / 3602 | 33.1 / 33.1 | 33.0 / 33.0 | 37.2 / 37.2 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 09-S2P2-E4-k64-r30p60-fgnet | 64 | FG-SERIAL | 12 | 0 | 0 | 12 | 740 | 3241 | 4 / 3602 | 33.1 / 33.1 | 32.7 / 32.9 | 37.6 / 39.6 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 10-S2P2-E4-k128 | 128 | N60 | 100 | 0 | 0 | 100 | 740 | 19 | 0 / 3602 | 33.1 / 33.1 | 32.9 / 33.0 | 39.2 / 39.2 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 11-S2P2-E4-k128-r30p60-fgnet | 128 | FG-SERIAL | 100 | 0 | 0 | 100 | 740 | 866 | 426 / 3602 | 32.9 / 32.9 | 32.9 / 33.0 | 37.9 / 39.9 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 12-S2P2-E4-k256 | 256 | N60 | 100 | 0 | 0 | 100 | 740 | 0 | 5 / 3602 | 32.9 / 33.0 | 33.0 / 33.1 | 39.4 / 39.4 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 13-S2P2-E4-k256-r30p60-fgnet | 256 | FG-SERIAL | 100 | 0 | 0 | 100 | 740 | 1230 | 1801 / 3602 | 33.0 / 33.0 | 33.0 / 33.3 | 38.5 / 39.6 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 14-S2P2-E4-k192 | 192 | N60 | 100 | 0 | 0 | 100 | 740 | 0 | 0 / 3602 | 33.0 / 33.0 | 33.3 / 33.3 | 39.4 / 39.4 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 15-S2P2-E4-k192-r30p60-fgnet-async2 | 192 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 189 | 1 / 3602 | 33.0 / 33.3 | 33.3 / 33.5 | 38.9 / 40.8 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 16-S2P2-E4-k64-r30p60-fgnet-async | 64 | FG-ASYNC | 99 | 0 | 0 | 99 | 740 | 1360 | 3 / 3602 | 33.3 / 33.3 | 33.5 / 33.9 | 40.8 / 40.8 | 0 / 0 |
| 2026-11-25 post-reset, battery | 2026-11-25T08-40-09Z | 17-S2P2-E4-k64-r30p60-fgnet-async2 | 64 | FG-ASYNC2 | 98 | 0 | 0 | 98 | 740 | 758 | 0 / 3602 | 33.3 / 34.2 | 34.0 / 34.3 | 40.8 / 41.2 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T09-48-14Z | 01-S2P2-E4-k192 | 192 | N60 | 73 | 0 | 27 | 100 (ratio 1.00) | 740 | 2 | 2 / 3602 | 33.6 / 34.2 | 33.9 / 34.2 | 37.1 / 39.4 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T09-48-14Z | 02-S2P2-E4-k192-r30p60-fgnet-async2 | 192 | FG-ASYNC2 | 54 | 46 | 0 | 54 | 740 | 146 | 71 / 3602 | 34.2 / 34.2 | 34.2 / 34.9 | 40.1 / 42.9 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T09-48-14Z | 03-S2P2-E4-k256 | 256 | N60 | 0 | 100 | 0 | 0 | 601 | 1 | 3151 / 3602 | 34.2 / 35.7 | 35.4 / 36.0 | 42.0 / 42.0 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T09-48-14Z | 04-S2P2-E4-k256-r30p60-fgnet-async2 | 256 | FG-ASYNC2 | 0 | 95 | 0 | 0 | 601 | 123 | 1124 / 3602 | 35.7 / 35.7 | 36.0 / 36.6 | 41.8 / 44.1 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T09-54-56Z | 01-S2P2-E4-k192-r30p60-fgnet-async2 | 192 | FG-ASYNC2 | 0 | 100 | 0 | 0 | 601 | 64 | 172 / 3602 | 36.8 / 36.8 | 36.8 / 36.9 | 40.6 / 44.5 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T09-54-56Z | 02-S2P2-E4-k256 | 256 | N60 | 0 | 100 | 0 | 0 | 601 | 1 | 3527 / 3602 | 37.3 / 37.3 | 37.3 / 37.7 | 43.7 / 43.7 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T09-54-56Z | 03-S2P2-E4-k256-r30p60-fgnet-async2 | 256 | FG-ASYNC2 | 0 | 100 | 0 | 0 | 601 | 116 | 1095 / 3602 | 37.3 / 37.3 | 37.7 / 38.2 | 43.2 / 45.5 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T09-54-56Z | 04-S2P2-E4-k192 | 192 | N60 | 0 | 100 | 0 | 0 | 601 | 1 | 4 / 3602 | 37.3 / 38.5 | 38.2 / 38.7 | 45.1 / 45.1 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T10-01-52Z | 01-S2P2-E4-k256 | 256 | N60 | 0 | 62 | 38 | 0 (ratio 1.00) | 601 | 1 | 3528 / 3602 | 38.5 / 38.5 | 38.3 / 38.3 | 41.6 / 42.7 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T10-01-52Z | 02-S2P2-E4-k256-r30p60-fgnet-async2 | 256 | FG-ASYNC2 | 0 | 99 | 0 | 0 | 601 | 140 | 1101 / 3602 | 38.5 / 38.5 | 38.3 / 39.0 | 43.5 / 46.0 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T10-01-52Z | 03-S2P2-E4-k192 | 192 | N60 | 0 | 100 | 0 | 0 | 601 | 0 | 4 / 3602 | 38.4 / 38.4 | 39.0 / 39.2 | 45.3 / 45.3 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T10-01-52Z | 04-S2P2-E4-k192-r30p60-fgnet-async2 | 192 | FG-ASYNC2 | 0 | 100 | 0 | 0 | 601 | 119 | 262 / 3602 | 38.4 / 39.5 | 39.2 / 39.5 | 44.3 / 46.8 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T10-08-48Z | 01-S2P2-E4-k256-r30p60-fgnet-async2 | 256 | FG-ASYNC2 | 0 | 99 | 0 | 0 | 601 | 141 | 1090 / 3602 | 39.5 / 39.8 | 39.4 / 39.8 | 43.6 / 47.7 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T10-08-48Z | 02-S2P2-E4-k192 | 192 | N60 | 0 | 100 | 0 | 0 | 601 | 0 | 10 / 3602 | 39.8 / 39.8 | 39.8 / 40.1 | 46.4 / 46.4 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T10-08-48Z | 03-S2P2-E4-k192-r30p60-fgnet-async2 | 192 | FG-ASYNC2 | 0 | 100 | 0 | 0 | 601 | 100 | 235 / 3602 | 39.8 / 39.8 | 40.1 / 40.6 | 45.1 / 47.7 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T10-08-48Z | 04-S2P2-E4-k256 | 256 | N60 | 0 | 100 | 0 | 0 | 601 | 0 | 2995 / 3602 | 39.8 / 40.7 | 40.6 / 40.7 | 46.8 / 46.8 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T10-15-44Z | 01-S2P2-E4-sched256 | sched 64-256 | N60 | 0 | 100 | 0 | 0 | 601 | 3434 | 15416 / 72000 | 40.7 / 40.7 | 39.8 / 40.0 | 43.1 / 44.2 | 0 / 0 |
| 2026-11-29 post-reset, battery | 2026-11-29T10-46-33Z | 01-S2P2-E4-sched256-r30p60-fgnet-async2 | sched 64-256 | FG-ASYNC2 | 0 | 99 | 0 | 0 | 601 | 7798 | 7665 / 72000 | 39.5 / 45.5 | 39.6 / 45.6 | 45.7 / 52.0 | 0 / 3 |
| 2026-11-29 post-reset, charger | 2026-11-29T11-23-40Z | 01-S2P2-E4-k192 | 192 | N60 | 0 | 76 | 0 | 0 | 601 | 1 | 12 / 3602 | 40.1 / 40.2 | 40.1 / 40.4 | 43.0 / 44.6 | 0 / 0 |
| 2026-11-29 post-reset, charger | 2026-11-29T11-23-40Z | 02-S2P2-E4-k192-r30p60-fgnet-async2 | 192 | FG-ASYNC2 | 0 | 99 | 0 | 0 | 601 | 102 | 235 / 3602 | 40.2 / 40.6 | 40.4 / 41.1 | 45.3 / 48.3 | 0 / 0 |
| 2026-11-29 post-reset, charger | 2026-11-29T11-23-40Z | 03-S2P2-E4-k256 | 256 | N60 | 0 | 100 | 0 | 0 | 601 | 1 | 3007 / 3602 | 41.2 / 41.3 | 41.2 / 41.4 | 47.2 / 47.2 | 0 / 0 |
| 2026-11-29 post-reset, charger | 2026-11-29T11-23-40Z | 04-S2P2-E4-k256-r30p60-fgnet-async2 | 256 | FG-ASYNC2 | 0 | 100 | 0 | 0 | 601 | 194 | 1083 / 3602 | 41.3 / 41.5 | 41.4 / 41.8 | 46.6 / 48.8 | 0 / 0 |
| N03 2026-12-01 post-reset, battery | 2026-12-01T06-59-07Z | 01-S2P2-E4-k192 | 192 | N60 | 100 | 0 | 0 | 100 | 740 | 1 | 1 / 3602 | 25.1 / 25.1 | 25.0 / 25.4 | 28.1 / 30.4 | 0 / 0 |
| N03 2026-12-01 post-reset, battery | 2026-12-01T06-59-07Z | 02-S2P2-E4-k192-r30p60-fgnet-async2 | 192 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 216 | 0 / 3602 | 25.0 / 26.2 | 25.4 / 26.2 | 31.3 / 34.4 | 0 / 0 |
| N03 2026-12-01 post-reset, battery | 2026-12-01T07-02-50Z | 01-S2P2-E4-k192-r30p60-fgnet-async2 | 192 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 220 | 0 / 3602 | 26.7 / 26.9 | 26.5 / 26.9 | 30.8 / 35.0 | 0 / 0 |
| N03 2026-12-01 post-reset, battery | 2026-12-01T07-02-50Z | 02-S2P2-E4-k192 | 192 | N60 | 100 | 0 | 0 | 100 | 740 | 0 | 0 / 3602 | 26.9 / 26.9 | 26.9 / 27.5 | 34.9 / 34.9 | 0 / 0 |
| N03 2026-12-01 post-reset, battery | 2026-12-01T07-06-31Z | 01-S2P2-E4-k192 | 192 | N60 | 74 | 0 | 26 | 100 (ratio 1.00) | 740 | 1 | 0 / 3602 | 27.7 / 27.7 | 27.5 / 27.5 | 30.8 / 32.5 | 0 / 0 |
| N03 2026-12-01 post-reset, battery | 2026-12-01T07-06-31Z | 02-S2P2-E4-k192-r30p60-fgnet-async2 | 192 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 184 | 1 / 3602 | 27.7 / 28.3 | 27.6 / 28.3 | 33.5 / 36.0 | 0 / 0 |
| N03 2026-12-01 post-reset, battery | 2026-12-01T07-10-26Z | 01-S2P2-E4-k192-r30p60-fgnet-async2 | 192 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 201 | 0 / 3602 | 28.5 / 28.5 | 28.0 / 28.3 | 31.9 / 35.9 | 0 / 0 |
| N03 2026-12-01 post-reset, battery | 2026-12-01T07-10-26Z | 02-S2P2-E4-k192 | 192 | N60 | 100 | 0 | 0 | 100 | 740 | 0 | 1 / 3602 | 28.5 / 28.8 | 28.3 / 28.8 | 35.5 / 35.5 | 0 / 0 |
| N03 2026-12-01 post-reset, battery | 2026-12-01T07-14-08Z | 01-S2P2-E4-k192 | 192 | N60 | 66 | 0 | 34 | 100 (ratio 1.00) | 740 | 1 | 0 / 3602 | 28.8 / 28.8 | 28.5 / 28.5 | 31.6 / 33.6 | 0 / 0 |
| N03 2026-12-01 post-reset, battery | 2026-12-01T07-14-08Z | 02-S2P2-E4-k192-r30p60-fgnet-async2 | 192 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 209 | 0 / 3602 | 28.8 / 28.8 | 28.4 / 28.8 | 34.0 / 36.6 | 0 / 0 |
| N03 2026-12-01 post-reset, battery | 2026-12-01T07-17-57Z | 01-S2P2-E4-k192-r30p60-fgnet-async2 | 192 | FG-ASYNC2 | 100 | 0 | 0 | 100 | 740 | 180 | 0 / 3602 | 29.1 / 29.1 | 28.8 / 29.3 | 32.9 / 36.7 | 0 / 0 |
| N03 2026-12-01 post-reset, battery | 2026-12-01T07-17-57Z | 02-S2P2-E4-k192 | 192 | N60 | 100 | 0 | 0 | 100 | 740 | 2 | 2 / 3602 | 29.1 / 29.6 | 29.3 / 29.6 | 36.2 / 36.2 | 0 / 0 |

**POCO, E4, k >= 64, launches 2026-10-17 … 2026-11-29 (the plan's population)** (122 jobs with a trace, 19 launches)

| group | jobs | launches | battery at start °C | battery max °C | host BATTERY max °C | SKIN max °C | ceilings | thermal status (frames / host) |
|---|---|---|---|---|---|---|---|---|
| 740 >= 90 % of the job | 59 | 7 | 26.0–33.8 | 26.5–34.2 | 27.0–34.7 | 34.2–41.8 | 740×59 | 0 / 0 |
| 740 > 0 and < 90 % (partial) | 12 | 7 | 28.0–34.7 | 28.0–35.2 | 28.3–35.2 | 35.0–42.9 | 740×12 | 0 / 0 |
| no 740 (< 1 %) | 51 | 15 | 34.2–41.3 | 34.7–45.5 | 35.4–45.6 | 40.0–52.0 | 265×1, 562×1, 601×49 | 0 / 0–3 |

**Same, native N60 + ASYNC + ASYNC2 only (the GPU-bound jobs; SERIAL and N30 idle the GPU between pairs and pick lower steps at any temperature)** (87 jobs with a trace, 19 launches)

| group | jobs | launches | battery at start °C | battery max °C | host BATTERY max °C | SKIN max °C | ceilings | thermal status (frames / host) |
|---|---|---|---|---|---|---|---|---|
| 740 >= 90 % of the job | 45 | 7 | 26.0–33.8 | 26.5–34.2 | 27.0–34.7 | 34.2–41.8 | 740×45 | 0 / 0 |
| 740 > 0 and < 90 % (partial) | 2 | 2 | 33.8–34.2 | 34.2–35.2 | 34.9–35.2 | 42.6–42.9 | 740×2 | 0 / 0 |
| no 740 (< 1 %) | 40 | 15 | 34.2–41.3 | 34.7–45.5 | 35.4–45.6 | 40.0–52.0 | 265×1, 562×1, 601×38 | 0 / 0–3 |

**N03 2026-12-01 (today, x6p, k = 192 native + ASYNC2, 6 launches)** (12 jobs with a trace, 6 launches)

| group | jobs | launches | battery at start °C | battery max °C | host BATTERY max °C | SKIN max °C | ceilings | thermal status (frames / host) |
|---|---|---|---|---|---|---|---|---|
| 740 >= 90 % of the job | 12 | 6 | 25.0–29.1 | 25.1–29.6 | 25.4–29.6 | 30.4–36.7 | 740×12 | 0 / 0 |
| 740 > 0 and < 90 % (partial) | 0 | 0 | – | – | – | – | – | – |
| no 740 (< 1 %) | 0 | 0 | – | – | – | – | – | – |

**Launch level: did the clock fall from 740 to a <= 601 MHz ceiling mid-launch?**

| run | s at 740 | fell | last 740 MHz moment | host BATTERY there °C | SKIN there °C | s after it | ceiling after |
|---|---|---|---|---|---|---|---|
| 2026-10-17T13-47-51Z | 0 | no (never 740) | – | – | – | – | – |
| 2026-10-18T17-15-01Z | 0 | no (never 740) | – | – | – | – | – |
| 2026-10-20T06-30-18Z | 529 | no | 06:40:52Z | 31.8 | 36.9 | 0 | – |
| 2026-10-21T08-42-33Z | 146 | **yes** | 08:46:25Z | 34.9 | 42.2 | 244 | 601 |
| 2026-10-24T13-22-36Z | 209 | **yes** | 13:27:25Z | 34.9 | 42.0 | 790 | 601 |
| 2026-10-25T08-00-43Z | 0 | no (never 740) | – | – | – | – | – |
| 2026-10-25T08-04-03Z | 0 | no (never 740) | – | – | – | – | – |
| 2026-10-25T08-07-23Z | 0 | no (never 740) | – | – | – | – | – |
| 2026-10-25T08-10-55Z | 0 | no (never 740) | – | – | – | – | – |
| 2026-11-25T07-55-37Z | 1006 | no | 08:15:51Z | 32.5 | 39.8 | 0 | – |
| 2026-11-25T08-18-08Z | 1009 | no | 08:38:22Z | 33.4 | 40.2 | 0 | – |
| 2026-11-25T08-40-09Z | 1011 | no | 09:00:24Z | 34.3 | 41.2 | 0 | – |
| 2026-11-29T09-48-14Z | 78 | **yes** | 09:50:15Z | 34.9 | 42.5 | 194 | 601 |
| 2026-11-29T09-54-56Z | 0 | no (never 740) | – | – | – | – | – |
| 2026-11-29T10-01-52Z | 0 | no (never 740) | – | – | – | – | – |
| 2026-11-29T10-08-48Z | 0 | no (never 740) | – | – | – | – | – |
| 2026-11-29T10-15-44Z | 0 | no (never 740) | – | – | – | – | – |
| 2026-11-29T10-46-33Z | 0 | no (never 740) | – | – | – | – | – |
| 2026-11-29T11-23-40Z | 0 | no (never 740) | – | – | – | – | – |
| 2026-12-01T06-59-07Z | 123 | no | 07:01:35Z | 26.2 | 34.4 | 0 | – |
| 2026-12-01T07-02-50Z | 123 | no | 07:05:18Z | 27.5 | 32.9 | 0 | – |
| 2026-12-01T07-06-31Z | 107 | no | 07:08:59Z | 28.3 | 36.0 | 0 | – |
| 2026-12-01T07-10-26Z | 123 | no | 07:12:55Z | 28.8 | 34.0 | 0 | – |
| 2026-12-01T07-14-08Z | 102 | no | 07:16:37Z | 28.8 | 36.6 | 0 | – |
| 2026-12-01T07-17-57Z | 123 | no | 07:20:25Z | 29.6 | 34.8 | 0 | – |

**Jobs where a host_thermal sensor reported status > 0** (dumpsys thermalservice per-sensor status; frames.csv thermal_state is the PowerManager status)

| run | job | sensors:status | first | clock while status > 0 |
|---|---|---|---|---|
| 2026-11-29T10-46-33Z | 01-S2P2-E4-sched256-r30p60-fgnet-async2 | SKIN:3 | 10:56:00Z | 718 s: 601:100%, 562:0%, 582:0% |
