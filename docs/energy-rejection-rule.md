# Energy launches: the burst-rejection rule

Frozen 2026-09-21. Code: `tools/energy_rule.py` (constants at the top); `tools/aggregate.py` applies it to
every launch whose `run.json` has `energySession: true`.

## Why

Power is whole-device battery power (`BatteryManager` current × voltage, ~1 Hz), so it carries everything
else the phone does. Two kinds of contamination showed up on the Poco X6 Pro:

- **bursts** — unattributed +1–2 W for 10–60 s inside one job, on a phone that passed the idle gate;
- **level shifts** — a background app (Google Photos, 2026-09-15) lifting a whole launch by ~1 W.

Up to 2026-09-19 such launches were rejected by eye. That invites selective exclusion, so the decision is
now mechanical and identical for every launch.

## The rule

Battery samples = the distinct (current, voltage) readings of a job's measure phase (~60 per 60 s job).

| Test | Statistic | Reject the launch when |
|---|---|---|
| **E1 burst** | per non-PRIMER job: samples above *job median + 0.4 W* | ≥ 5 consecutive, or ≥ 8 in total |
| **E2 level** | the launch's PRIMER median vs the lowest PRIMER median of its session | more than 0.4 W above it |

- A launch that trips either test is dropped **whole**, never per job.
- A session = energy launches whose start times chain with gaps ≤ 15 min. Contamination only adds power, so
  the session minimum is the E2 reference; the PRIMER is the same fixed workload in every launch.
- The rule only adds rejections. A manual `run.json.rejected` (with its written reason) still stands.
- Blind spot: a session contaminated evenly from first launch to last. `tools/android_idle_check.py` gates
  that before the session starts.
- 0.4 W ≈ 3× the within-job robust σ of a clean Poco job (0.09–0.14 W). A new device gets its own σ check
  before its first energy session; the structure of the rule does not change.

**Calibration disclosure (for the paper):** the constants were chosen while looking at the 21 Poco launches
of 2026-09-09 … 2026-09-19, so for those sessions the rule is post hoc. Every later session is judged blind.

## What it did to the existing sessions

`python3 tools/energy_rule.py results/android/NeonSwarmResults`

| Session | Launches | Rule | By eye before |
|---|---|---|---|
| 2026-09-09 FG/control | 3 | **rejects `11-55-59Z`** (E1: FG job, 11 samples / run of 5; its FG mean was 2.81 W vs 2.43–2.46 W) | all 3 kept |
| 2026-09-10 copies | 3 | **rejects `02-16-52Z`, `02-19-25Z`** (E1 + E2: PRIMER 1.87 / 1.96 W vs 1.21 W) | all 3 kept |
| 2026-09-15 | 6 | rejects 5; passes `05-44-32Z` | whole session rejected (Photos backup) — stays rejected |
| 2026-09-19 | 9 | rejects `04-47-25Z`, `04-53-35Z`, `04-59-47Z`; passes the other 6 | the same three — the provisional rejections are confirmed |

Headline numbers after the rule (`tools/aggregate.py --runs …`, median [min–max] of per-job mean power):

| Session | FG | control | copies-only FG | its control |
|---|---|---|---|---|
| 2026-09-19 (brightness 59) — the dataset to cite | 2.58 W [2.54–2.61] ×3 | 1.18 W [1.14–1.18] ×3 | 1.18 W [1.17–1.21] ×3 | 1.17 W [1.15–1.18] ×3 |
| 2026-09-09 | 2.44 W ×2 | 1.12 W ×2 | | |
| 2026-09-10 (brightness 49) | | | 1.09 W ×1 | 1.16 W ×1 |

The 2026-09-19 numbers are unchanged. The older sets shrink to 2 and 1 launches; they still agree with the
conclusion (inference ≈ +1.3–1.4 W, hand-off free) but are supporting evidence only. Note also that the
2026-09-09 launches ran with the phone's battery saver on (`stateStart.lowPowerMode: true`), the 2026-09-19
ones with it off — another reason to cite only 2026-09-19.

## Addendum 2026-10-26: long scheduled sessions (§7)

Written before any §7 energy cell was computed; only the whole-job verdicts and the PRIMER readings had been seen.

The rule above assumes a job is one constant workload of about 60 s. The §7 sessions (2026-10-24, POCO) are one job
of 25–50 min whose content level *k* steps every 60 s of simulation time by design (`lightLoopSchedule`), so the job
median mixes five workloads and every k = 256 minute sits above "median + 0.4 W". The whole-job E1 therefore rejects
all five sessions (`tools/energy_rule.py`: 15–325 samples above, runs of 4–124) whether or not anything else ran.
For these sessions the same tests are applied to the unit they were built for:

- **E1 per segment.** A segment is a maximal run of measure frames with constant (`light_loop`, `mode`), i.e. one
  constant workload of ~60 s of simulation time (53–123 battery samples, since LOW_POWER runs slower than real time).
  Same constants (0.4 W, ≥ 5 consecutive or ≥ 8 in total). A tripped segment is left out of every energy cell; the
  session is not dropped whole, because one session holds ~26 such workloads (a whole-launch drop would discard 25
  clean minutes for one burst). Segments with < 5 samples get no verdict and are left out too.
- **E2 per slot.** The five sessions ran back to back in one slot (each starts within minutes of the previous one's
  end), so their PRIMERs share one reference: the lowest PRIMER median of the slot. A session whose PRIMER is more than
  0.4 W above it is dropped whole from energy (its pacing and GPU cells stay: contamination adds power, not frames).
- Pacing and GPU-time cells use every segment; only energy uses the filter.

- **Sweep launches** (a §5.3 battery block: 15 constant jobs in one launch, ~22 min) are long launches too: E1 is
  applied per job (each job is one unit) and a tripped job is left out of energy, not the launch.

Result (`tools/energy_rule.py --units <run dirs>`, 2026-10-26):

| Launch | Units | E1 tripped (left out of energy) | PRIMER W | E2 (slot ref. 1.49 W) |
|---|---|---|---|---|
| `2026-10-24T13-22-36Z` battery block | 15 jobs | 1: FG-ASYNC *k* = 256 (11 above / run 4) | 1.62 | ok |
| `2026-10-24T13-44-57Z` N60 session | 26 | 0 | 1.54 | ok |
| `2026-10-24T14-14-08Z` ASYNC SUSTAINED | 26 | 6 (*k* 0, 64 ×2, 128, 256 ×2) | 1.57 | ok |
| `2026-10-24T14-46-45Z` ASYNC LOW_POWER | 26 | 3 (*k* 0, 64, 192) | 1.60 | ok |
| `2026-10-24T15-38-00Z` ASYNC2 LOW_POWER | 26 | 5 (*k* 0, 64 ×3, 192) | **2.40** | **energy dropped** |
| `2026-10-24T16-16-29Z` switch series | 31 | 0 | 1.49 | ok |
| `2026-10-18T17-15-01Z` (10-19 WIB battery sweep) | 10 jobs | 2: E3 native, *k* = 512 FG (neither in Table 11) | 1.47 | ok (own slot) |

The whole-launch verdicts of the main table reject all of these launches. Under this addendum the §7 energy cells
keep all 26 N60 units and 64 of the 78 FG units (the 21 clean units of ASYNC2 LOW_POWER then fall to E2), and pacing
keeps every frame.
