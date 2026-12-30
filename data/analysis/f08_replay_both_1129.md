# F08(b) for the 2026-11-29 sessions: Table S14's lower rows on both window sets (RE-20261201-2, R2-09)

Generated 2026-12-01 by
`tools/f08_replay_both.py --table docs/ks/reanalysis/M3-poco-20261129-table.json --sessions 2026-11-29T10-15-44Z,2026-11-29T10-46-33Z`
(cost table = M3's, built from the two 2026-11-29 sessions, switch cost from `2026-10-24T16-16-29Z`; modes N60 and
FG-ASYNC2 SUSTAINED; FG-ASYNC2-LP is not in this table, so the energy pass excludes nothing). The generic header lines
below are the tool's and name the 10-24 sessions; the tables are the 11-29 replay. The 10-24 tables of
`f08_replay_both.md` are reproduced unchanged by the same tool version (checked 2026-12-01).

Compact, Table S14 lower rows (all 1500 / feasible 900): fixed N60 42.84 / 33.82 mJ, 17.14 / 0.01 % late; fixed
FG-ASYNC2 SUSTAINED 65.29 / 60.50 mJ, 8.52 / 0.00 %; energy oracle (N60 fallback) 42.84 / 33.82, 17.13 / 0.01 %, latency
0 / 0; GPU-time oracle (Lmax 3, N60 fallback) 53.01 / 50.77 mJ, 17.13 / 0.01 %, latency 1.20 / 2.00 periods, 0.40 / 0.67
switches per minute.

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

Windows: all 1500; feasible 900 (counted here: 900); infeasible 600. Replayed modes: FG-ASYNC2, N60 (N30 not in the table).

| policy | mJ/frame, all windows | late %, all | mJ/frame, feasible | late %, feasible | added latency (periods) all / feasible | switches/min all / feasible | windows on time (predicted) all / feasible |
|---|---:|---:|---:|---:|---:|---:|---:|
| fixed N60 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| fixed FG-ASYNC2 | 65.29 | 8.52 | 60.50 | 0.00 | 3.00 / 3.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| oracle (all = feasible + N60 fallback) [policy_replay over all: 33.82 mJ with 600 windows missing] | 42.84 | 17.13 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| threshold d=0.1 h=2 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |
| energy-aware | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |

### Objective: energy (printed by policy_replay: `energy`), excluded modes: FG-ASYNC2-LP, Lmax = 3

Windows: all 1500; feasible 900 (counted here: 900); infeasible 600. Replayed modes: FG-ASYNC2, N60 (N30 not in the table).

| policy | mJ/frame, all windows | late %, all | mJ/frame, feasible | late %, feasible | added latency (periods) all / feasible | switches/min all / feasible | windows on time (predicted) all / feasible |
|---|---:|---:|---:|---:|---:|---:|---:|
| fixed N60 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| fixed FG-ASYNC2 | 65.29 | 8.52 | 60.50 | 0.00 | 3.00 / 3.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| oracle (all = feasible + N60 fallback) [policy_replay over all: 33.82 mJ with 600 windows missing] | 42.84 | 17.13 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| threshold d=0.1 h=2 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |
| energy-aware | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |

### Objective: GPU time (printed by policy_replay: `GPU`), excluded modes: none, Lmax = 1

Windows: all 1500; feasible 900 (counted here: 900); infeasible 600. Replayed modes: FG-ASYNC2, N60 (N30 not in the table).

| policy | mJ/frame, all windows | late %, all | mJ/frame, feasible | late %, feasible | added latency (periods) all / feasible | switches/min all / feasible | windows on time (predicted) all / feasible |
|---|---:|---:|---:|---:|---:|---:|---:|
| fixed N60 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| fixed FG-ASYNC2 | 65.29 | 8.52 | 60.50 | 0.00 | 3.00 / 3.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| oracle (all = feasible + N60 fallback) [policy_replay over all: 33.82 mJ with 600 windows missing] | 42.84 | 17.13 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| threshold d=0.1 h=2 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |

### Objective: GPU time (printed by policy_replay: `GPU`), excluded modes: none, Lmax = 3

Windows: all 1500; feasible 900 (counted here: 900); infeasible 600. Replayed modes: FG-ASYNC2, N60 (N30 not in the table).

| policy | mJ/frame, all windows | late %, all | mJ/frame, feasible | late %, feasible | added latency (periods) all / feasible | switches/min all / feasible | windows on time (predicted) all / feasible |
|---|---:|---:|---:|---:|---:|---:|---:|
| fixed N60 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| fixed FG-ASYNC2 | 65.29 | 8.52 | 60.50 | 0.00 | 3.00 / 3.00 | 0.00 / 0.00 | 900/1500 / 900/900 |
| oracle (all = feasible + N60 fallback) [policy_replay over all: 50.77 mJ with 600 windows missing] | 53.01 | 17.13 | 50.77 | 0.01 | 1.20 / 2.00 | 0.40 / 0.67 | 900/1500 / 900/900 |
| threshold d=0.1 h=2 | 42.84 | 17.14 | 33.82 | 0.01 | 0.00 / 0.00 | 0.00 / 0.00 | see note |
