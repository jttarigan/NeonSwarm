# F08(b): Table 7 on both window sets (all 1500, feasible 900)

Serves the revision plan of 2026-12-01, item F08 (b). Generated 2026-12-01 by `tools/f08_replay_both.py`, which runs
`tools/policy_replay.py`'s replay() unchanged over three window subsets of the N60 session trace
`results/android/NeonSwarmResults/2026-10-24T13-44-57Z/01-S2P2-E4-sched256` (the four session traces replay identically; checked by running the
documented commands of the study text (s7, not released) lines 176-180 on all four, which reproduce Table 7: N60 43.68, FG-ASYNC
81.41, FG-ASYNC-LP 65.90, ASYNC2-LP –, oracle 35.83 (energy) / 45.71 (GPU time, Lmax ≥ 2), threshold and energy-aware 43.68).

**Modes actually replayed (four, from the four 10-24 session traces):** N60, FG-ASYNC (SUSTAINED_SPEED),
FG-ASYNC-LP (ASYNC, LOW_POWER), FG-ASYNC2-LP (ASYNC2, LOW_POWER). FG-ASYNC2-LP has no energy cells (its session failed
the E2 level test: `--no-power 2026-10-24T15-38-00Z`), so the energy objective runs without it. No SERIAL mode, no
ASYNC2 SUSTAINED, no N30 is in the cost table. The cost table comes from the four sessions (`policy_replay.py table`),
not from Table S10; the switch run 2026-10-24T16-16-29Z gives only the switch cost.

Feasible window = some selectable mode is on time there under the cost table (late ≤ 1 %, speed ≥ 0.99, latency ≤ Lmax):
the oracle's own test. "Windows on time" = predicted from the cost table (ok at any latency), not observed. Threshold
and energy-aware rows equal fixed N60 on every set (they never leave N60); their windows on time are N60's.

### Objective: energy (printed by policy_replay: `energy`), excluded modes: FG-ASYNC2-LP, Lmax = 1

Windows: all 1500; feasible 900 (counted here: 900); infeasible 600. Replayed modes: FG-ASYNC, FG-ASYNC-LP, N60 (N30 not in the table).

| policy | mJ/frame, all windows | late %, all | mJ/frame, feasible | late %, feasible | added latency (periods) all / feasible | switches/min all / feasible | windows on time (predicted) all / feasible |
|---|---:|---:|---:|---:|---:|---:|---:|
| fixed N60 | 43.68 | 7.00 | 35.83 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| fixed FG-ASYNC | 81.41 | 28.93 | 67.71 | 14.89 | 2.00 / 2.00 | 0.00 / 0.00 | 600/1500 / 600/900 |
| fixed FG-ASYNC-LP | 65.90 | 50.00 | 59.81 | 50.00 | 2.00 / 2.00 | 0.00 / 0.00 | 0/1500 / 0/900 |
| oracle (all = feasible + N60 fallback) [policy_replay over all: 35.83 mJ with 600 windows missing] | 43.69 | 7.00 | 35.83 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| threshold d=0.1 h=2 | 43.68 | 7.00 | 35.83 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |
| energy-aware | 43.68 | 7.00 | 35.83 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |

### Objective: energy (printed by policy_replay: `energy`), excluded modes: FG-ASYNC2-LP, Lmax = 3

Windows: all 1500; feasible 900 (counted here: 900); infeasible 600. Replayed modes: FG-ASYNC, FG-ASYNC-LP, N60 (N30 not in the table).

| policy | mJ/frame, all windows | late %, all | mJ/frame, feasible | late %, feasible | added latency (periods) all / feasible | switches/min all / feasible | windows on time (predicted) all / feasible |
|---|---:|---:|---:|---:|---:|---:|---:|
| fixed N60 | 43.68 | 7.00 | 35.83 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| fixed FG-ASYNC | 81.41 | 28.93 | 67.71 | 14.89 | 2.00 / 2.00 | 0.00 / 0.00 | 600/1500 / 600/900 |
| fixed FG-ASYNC-LP | 65.90 | 50.00 | 59.81 | 50.00 | 2.00 / 2.00 | 0.00 / 0.00 | 0/1500 / 0/900 |
| oracle (all = feasible + N60 fallback) [policy_replay over all: 35.83 mJ with 600 windows missing] | 43.69 | 7.00 | 35.83 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| threshold d=0.1 h=2 | 43.68 | 7.00 | 35.83 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |
| energy-aware | 43.68 | 7.00 | 35.83 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |

### Objective: GPU time (printed by policy_replay: `GPU`), excluded modes: none, Lmax = 1

Windows: all 1500; feasible 900 (counted here: 900); infeasible 600. Replayed modes: FG-ASYNC, FG-ASYNC-LP, FG-ASYNC2-LP, N60 (N30 not in the table).

| policy | mJ/frame, all windows | late %, all | mJ/frame, feasible | late %, feasible | added latency (periods) all / feasible | switches/min all / feasible | windows on time (predicted) all / feasible |
|---|---:|---:|---:|---:|---:|---:|---:|
| fixed N60 | 43.68 | 7.00 | 35.83 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| fixed FG-ASYNC | 81.41 | 28.93 | 67.71 | 14.89 | 2.00 / 2.00 | 0.00 / 0.00 | 600/1500 / 600/900 |
| fixed FG-ASYNC-LP | 65.90 | 50.00 | 59.81 | 50.00 | 2.00 / 2.00 | 0.00 / 0.00 | 0/1500 / 0/900 |
| fixed FG-ASYNC2-LP | – | 48.42 | – | 47.36 | 3.00 / 3.00 | 0.00 / 0.00 | 0/1500 / 0/900 |
| oracle (all = feasible + N60 fallback) [policy_replay over all: 35.83 mJ with 600 windows missing] | 43.69 | 7.00 | 35.83 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| threshold d=0.1 h=2 | 43.68 | 7.00 | 35.83 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |

### Objective: GPU time (printed by policy_replay: `GPU`), excluded modes: none, Lmax = 3

Windows: all 1500; feasible 900 (counted here: 900); infeasible 600. Replayed modes: FG-ASYNC, FG-ASYNC-LP, FG-ASYNC2-LP, N60 (N30 not in the table).

| policy | mJ/frame, all windows | late %, all | mJ/frame, feasible | late %, feasible | added latency (periods) all / feasible | switches/min all / feasible | windows on time (predicted) all / feasible |
|---|---:|---:|---:|---:|---:|---:|---:|
| fixed N60 | 43.68 | 7.00 | 35.83 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| fixed FG-ASYNC | 81.41 | 28.93 | 67.71 | 14.89 | 2.00 / 2.00 | 0.00 / 0.00 | 600/1500 / 600/900 |
| fixed FG-ASYNC-LP | 65.90 | 50.00 | 59.81 | 50.00 | 2.00 / 2.00 | 0.00 / 0.00 | 0/1500 / 0/900 |
| fixed FG-ASYNC2-LP | – | 48.42 | – | 47.36 | 3.00 / 3.00 | 0.00 / 0.00 | 0/1500 / 0/900 |
| oracle (all = feasible + N60 fallback) [policy_replay over all: 45.71 mJ with 600 windows missing] | 49.61 | 7.13 | 45.71 | 0.22 | 0.40 / 0.67 | 0.40 / 0.67 | 900/1500 / 900/900 |
| threshold d=0.1 h=2 | 43.68 | 7.00 | 35.83 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |

## Compact: Table 7 rows on both window sets

Read off the tables above (energy objective for the energy column, GPU-time objective row for the GPU-time oracle at
Lmax 3; fixed modes and threshold rows are the same under both objectives and every Lmax).

| Table 7 row | mJ/frame all 1500 / feasible 900 | late % all / feasible | windows on time (predicted) all / feasible | added latency all / feasible |
|---|---:|---:|---:|---:|
| fixed N60 | 43.68 / 35.83 | 7.00 / 0.01 | 900/1500 / 900/900 | 0 / 0 |
| fixed FG-ASYNC SUSTAINED | 81.41 / 67.71 | 28.93 / 14.89 | 600/1500 / 600/900 | 2 / 2 |
| fixed FG-ASYNC LOW_POWER | 65.90 / 59.81 | 50.00 / 50.00 | 0/1500 / 0/900 | 2 / 2 |
| fixed FG-ASYNC2 LOW_POWER | – (energy rejected) / – | 48.42 / 47.36 | 0/1500 / 0/900 | 3 / 3 |
| threshold, energy-aware threshold | 43.68 / 35.83 | 7.00 / 0.01 | = N60 | 0 / 0 |
| oracle, energy objective | 43.69 (N60 fallback) / 35.83 | 7.00 / 0.01 | 900/1500 / 900/900 | 0 / 0 |
| oracle, GPU-time objective (Lmax ≥ 2) | 49.61 (N60 fallback) / 45.71 | 7.13 / 0.22 | 900/1500 / 900/900 | 0.40 / 0.67 |

Note on "windows on time" for fixed modes: Table 7 prints the share *observed* in each mode's own session (60 %, 40 %,
0 %, 0 %); the counts here are *predicted* from the cost table; the `--validate` lines of the documented replay print
predicted = observed per constant-k run (900/1500 N60, 600/1500 FG-ASYNC, 0/1500 FG-ASYNC-LP).
Per-window observed (strict 1-s rule): N60 903/1500, FG-ASYNC 514/1500 (same validate lines).

Sources: `results/android/NeonSwarmResults/2026-10-24T13-44-57Z`, `14-14-08Z`, `14-46-45Z`, `15-38-00Z` (sessions),
`2026-10-24T16-16-29Z` (switch cost only); `tools/policy_replay.py` (unchanged), `tools/f08_replay_both.py`.
