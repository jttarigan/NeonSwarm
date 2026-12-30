# F08(b): Table 7 on both window sets (all 1500, feasible 900)

Serves the revision plan of 2026-12-01, item F08 (b). Generated 2026-12-01 by `tools/f08_replay_both.py`, which runs
`tools/policy_replay.py`'s replay() unchanged over three window subsets of the N60 session trace
`results/android/NeonSwarmResults/2026-11-29T10-15-44Z/01-S2P2-E4-sched256` (the four session traces replay identically; checked by running the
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

Windows: all 1500; feasible 900 (counted here: 900); infeasible 600. Replayed modes: FG-ASYNC, FG-ASYNC-LP, FG-ASYNC2, N60 (N30 not in the table).

| policy | mJ/frame, all windows | late %, all | mJ/frame, feasible | late %, feasible | added latency (periods) all / feasible | switches/min all / feasible | windows on time (predicted) all / feasible |
|---|---:|---:|---:|---:|---:|---:|---:|
| fixed N60 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| fixed FG-ASYNC | 65.16 | 21.62 | 58.39 | 2.70 | 2.00 / 2.00 | 0.00 / 0.00 | 600/1500 / 600/900 |
| fixed FG-ASYNC-LP | 56.86 | 50.00 | 51.46 | 50.00 | 2.00 / 2.00 | 0.00 / 0.00 | 0/1500 / 0/900 |
| fixed FG-ASYNC2 | 65.29 | 8.52 | 60.50 | 0.00 | 3.00 / 3.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| oracle (all = feasible + N60 fallback) [policy_replay over all: 33.82 mJ with 600 windows missing] | 42.84 | 17.13 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| threshold d=0.1 h=2 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |
| energy-aware | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |

### Objective: energy (printed by policy_replay: `energy`), excluded modes: FG-ASYNC2-LP, Lmax = 3

Windows: all 1500; feasible 900 (counted here: 900); infeasible 600. Replayed modes: FG-ASYNC, FG-ASYNC-LP, FG-ASYNC2, N60 (N30 not in the table).

| policy | mJ/frame, all windows | late %, all | mJ/frame, feasible | late %, feasible | added latency (periods) all / feasible | switches/min all / feasible | windows on time (predicted) all / feasible |
|---|---:|---:|---:|---:|---:|---:|---:|
| fixed N60 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| fixed FG-ASYNC | 65.16 | 21.62 | 58.39 | 2.70 | 2.00 / 2.00 | 0.00 / 0.00 | 600/1500 / 600/900 |
| fixed FG-ASYNC-LP | 56.86 | 50.00 | 51.46 | 50.00 | 2.00 / 2.00 | 0.00 / 0.00 | 0/1500 / 0/900 |
| fixed FG-ASYNC2 | 65.29 | 8.52 | 60.50 | 0.00 | 3.00 / 3.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| oracle (all = feasible + N60 fallback) [policy_replay over all: 33.82 mJ with 600 windows missing] | 42.84 | 17.13 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| threshold d=0.1 h=2 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |
| energy-aware | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |

### Objective: GPU time (printed by policy_replay: `GPU`), excluded modes: none, Lmax = 1

Windows: all 1500; feasible 900 (counted here: 900); infeasible 600. Replayed modes: FG-ASYNC, FG-ASYNC-LP, FG-ASYNC2, FG-ASYNC2-LP, N60 (N30 not in the table).

| policy | mJ/frame, all windows | late %, all | mJ/frame, feasible | late %, feasible | added latency (periods) all / feasible | switches/min all / feasible | windows on time (predicted) all / feasible |
|---|---:|---:|---:|---:|---:|---:|---:|
| fixed N60 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| fixed FG-ASYNC | 65.16 | 21.62 | 58.39 | 2.70 | 2.00 / 2.00 | 0.00 / 0.00 | 600/1500 / 600/900 |
| fixed FG-ASYNC-LP | 56.86 | 50.00 | 51.46 | 50.00 | 2.00 / 2.00 | 0.00 / 0.00 | 0/1500 / 0/900 |
| fixed FG-ASYNC2 | 65.29 | 8.52 | 60.50 | 0.00 | 3.00 / 3.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| fixed FG-ASYNC2-LP | 46.00 | 48.53 | 40.90 | 47.55 | 3.00 / 3.00 | 0.00 / 0.00 | 0/1500 / 0/900 |
| oracle (all = feasible + N60 fallback) [policy_replay over all: 33.82 mJ with 600 windows missing] | 42.84 | 17.13 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| threshold d=0.1 h=2 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |

### Objective: GPU time (printed by policy_replay: `GPU`), excluded modes: none, Lmax = 3

Windows: all 1500; feasible 900 (counted here: 900); infeasible 600. Replayed modes: FG-ASYNC, FG-ASYNC-LP, FG-ASYNC2, FG-ASYNC2-LP, N60 (N30 not in the table).

| policy | mJ/frame, all windows | late %, all | mJ/frame, feasible | late %, feasible | added latency (periods) all / feasible | switches/min all / feasible | windows on time (predicted) all / feasible |
|---|---:|---:|---:|---:|---:|---:|---:|
| fixed N60 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| fixed FG-ASYNC | 65.16 | 21.62 | 58.39 | 2.70 | 2.00 / 2.00 | 0.00 / 0.00 | 600/1500 / 600/900 |
| fixed FG-ASYNC-LP | 56.86 | 50.00 | 51.46 | 50.00 | 2.00 / 2.00 | 0.00 / 0.00 | 0/1500 / 0/900 |
| fixed FG-ASYNC2 | 65.29 | 8.52 | 60.50 | 0.00 | 3.00 / 3.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| fixed FG-ASYNC2-LP | 46.00 | 48.53 | 40.90 | 47.55 | 3.00 / 3.00 | 0.00 / 0.00 | 0/1500 / 0/900 |
| oracle (all = feasible + N60 fallback) [policy_replay over all: 50.17 mJ with 600 windows missing] | 52.65 | 17.17 | 50.17 | 0.07 | 1.00 / 1.67 | 0.60 / 1.00 | 900/1500 / 900/900 |
| threshold d=0.1 h=2 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |
