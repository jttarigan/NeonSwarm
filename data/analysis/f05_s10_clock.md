# F05: GPU clock per job of Table S10's launch, and the 10-24 Table 7 sessions

Serves the revision plan of 2026-12-01, item F05 (Table S10 caption says all fifteen cells "share one device state"; s7:84-85).
Generated 2026-12-01 from `data/analysis/clock_vs_temp.csv` (`tools/clock_vs_temp.py --context`, which reads
`results/android/perfetto/gpufreq_2026-10-24T13-22-36Z.pftrace` through `tools/gpufreq_by_job.py`'s weighting) and checked
against `results/android/NeonSwarmResults/2026-10-24T13-22-36Z/gpufreq.txt` (same per-job shares). Battery = frames.csv
`battery_temp_c` (first measure frame / max); SKIN = host_thermal.csv in the job window. Thermal status 0 in every job (frames and host).

## Table S10 launch `2026-10-24T13-22-36Z` (battery, build afc7521)

| job | k | mode | 740 MHz % | 601 MHz % | ceiling MHz | clock events | battery °C start / max | SKIN °C start / max |
|---|---|---|---|---|---|---|---|---|
| 01-S2P2-E4-k64-r30p60-fgnet-async | 64 | FG-ASYNC | 100 | 0 | 740 | 1419 | 33.4 / 33.8 | 38.6 / 40.7 |
| 02-S2P2-E4-k64-r30p60-fgnet-async2 | 64 | FG-ASYNC2 | 99 | 0 | 740 | 858 | 33.8 / 33.8 | 40.8 / 41.6 |
| 03-S2P2-E4-k64-r30p60-fgnet-n30 | 64 | N30 | 37 | 15 | 740 | 1512 | 33.8 / 33.8 | 41.5 / 41.5 |
| 04-S2P2-E4-k128-r30p60-fgnet-async | 128 | FG-ASYNC | 100 | 0 | 740 | 1020 | 33.8 / 33.8 | 38.4 / 41.8 |
| 05-S2P2-E4-k128-r30p60-fgnet-async2 | 128 | FG-ASYNC2 | 13 | 87 | 740 | 463 | 33.8 / 35.2 | 41.8 / 42.6 |
| 06-S2P2-E4-k128-r30p60-fgnet-n30 | 128 | N30 | 0 | 100 | 601 | 723 | 35.2 / 35.2 | 41.8 / 41.8 |
| 07-S2P2-E4-k256-r30p60-fgnet-async | 256 | FG-ASYNC | 0 | 99 | 601 | 1453 | 35.2 / 35.3 | 40.0 / 42.8 |
| 08-S2P2-E4-k256-r30p60-fgnet-async2 | 256 | FG-ASYNC2 | 0 | 100 | 601 | 427 | 35.3 / 36.0 | 42.4 / 43.1 |
| 09-S2P2-E4-k256-r30p60-fgnet-n30 | 256 | N30 | 0 | 100 | 601 | 167 | 36.0 / 36.0 | 42.8 / 42.8 |
| 10-S2P2-E4-k64 | 64 | N60 | 0 | 100 | 601 | 664 | 36.0 / 36.0 | 40.0 / 40.0 |
| 11-S2P2-E4-k64-r30p60-fgnet | 64 | FG-SERIAL | 0 | 100 | 601 | 1128 | 36.0 / 36.0 | 40.3 / 42.4 |
| 12-S2P2-E4-k128 | 128 | N60 | 0 | 100 | 601 | 1 | 35.7 / 35.7 | 42.1 / 42.1 |
| 13-S2P2-E4-k128-r30p60-fgnet | 128 | FG-SERIAL | 0 | 100 | 601 | 748 | 35.7 / 35.7 | 41.0 / 42.8 |
| 14-S2P2-E4-k256 | 256 | N60 | 0 | 100 | 601 | 0 | 35.7 / 36.0 | 41.6 / 41.6 |
| 15-S2P2-E4-k256-r30p60-fgnet | 256 | FG-SERIAL | 0 | 99 | 601 | 1380 | 36.0 / 36.0 | 41.0 / 42.2 |

Reading: jobs 01-04 had a 740 MHz ceiling (01, 02, 04 at 740 for 99-100 % of the job; 03 = N30 k64 at 740 for 37 %,
the rest on lower steps, as every N30/SERIAL job picks lower steps when the GPU idles between frames). Job 05 (FG-ASYNC2
k128) is where the clock fell: 740 for 13 %, 601 for 87 %; the last 740 MHz moment of the launch is 13:27:25Z with the
host BATTERY sensor at 34.9 °C and SKIN at 42.0 °C (clock_vs_temp.md, launch-level table). Jobs 06-15 ran with a 601
MHz ceiling (0 % at 740). So the fifteen cells do NOT share one clock state: 4 jobs at a 740 ceiling, 1 mixed, 10 at 601.
The k = 64 ASYNC cell (job 01, 740) and the k = 64 native cell (job 10, 601) were measured in different clock states
(the reviewer's "+3.5 ms" C06 counter-example).

## The four Table 7 sessions and the switch run (same day)

| run | job | gpufreq.txt in run dir | Perfetto trace in results/android/perfetto | battery °C start / max (k ≥ 64 frames) | SKIN °C start / max |
|---|---|---|---|---|---|
| 2026-10-24T13-44-57Z | 01-S2P2-E4-sched256 | no | no | 34.5 / 34.5 | 37.5 / 38.7 |
| 2026-10-24T14-14-08Z | 01-S2P2-E4-sched256-r30p60-fgnet-async | no | no | 33.6 / 37.8 | 40.7 / 45.9 |
| 2026-10-24T14-46-45Z | 01-S2P2-E4-sched256-r30p60-fgnet-async | no | no | 35.7 / 35.7 | 38.3 / 38.6 |
| 2026-10-24T15-38-00Z | 01-S2P2-E4-sched256-r30p60-fgnet-async2 | no | no | 33.0 / 33.9 | 38.1 / 39.1 |
| 2026-10-24T16-16-29Z | 01-S2P2-E4-k128-switch-r30p60-fgnet-async | no | no | 33.4 / 34.2 | 36.9 / 40.8 |

Confirmed: none of `2026-10-24T13-44-57Z`, `14-14-08Z`, `14-46-45Z`, `15-38-00Z` (the four sessions behind Table 7) nor
the switch run `16-16-29Z` has a `gpufreq.txt`, and `results/android/perfetto/` holds only one 10-24 trace
(`gpufreq_2026-10-24T13-22-36Z.pftrace`, span 13:22:31-13:41:43Z per its gpufreq.txt header, which ends before the first
session starts at 13:44:57Z). Their GPU clock is unmeasured. Their battery at start (33.0-35.7 °C) lies around the
crossing temperature of F03 (34.9 °C host BATTERY at the last 740 MHz moment in all three launches that fell), so the
clock state of the sessions cannot be inferred from temperature either; state "no clock trace".

Sources: `results/android/NeonSwarmResults/2026-10-24T*/` (gpufreq.txt, frames.csv, host_thermal.csv),
`results/android/perfetto/gpufreq_2026-10-24T13-22-36Z.pftrace` and the study text (s7, not released) lines 80-111 (Table S10).
