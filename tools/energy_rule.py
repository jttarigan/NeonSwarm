#!/usr/bin/env python3
"""The burst-rejection rule for energy launches: one fixed test, applied to every launch alike.

Whole-device battery power also carries whatever else the phone is doing. A quiet Poco still throws
unattributed +1-2 W bursts of 10-60 s, and a background app (2026-09-15) lifts a whole launch
by ~1 W. Rejecting such launches by eye invites selective exclusion, so the decision is mechanical:

  E1 burst  any non-PRIMER job where the battery power stays above  job median + DELTA_W  for
            >= RUN_SAMPLES consecutive battery samples, or for >= TOTAL_SAMPLES samples in total.
  E2 level  the launch's PRIMER job (the same fixed workload in every launch) has a median power more
            than DELTA_W above the lowest PRIMER median of its session. Contamination only ever adds
            power, so the session minimum is the reference. A session is the set of energy launches
            of one device whose start times chain with gaps <= SESSION_GAP_S.

A launch that trips either test is dropped whole, never per job. The rule only adds rejections: a
launch marked `rejected` in its run.json stays rejected whatever the rule says. It cannot see a
session that is contaminated evenly from its first launch to its last; tools/android_idle_check.py
gates that before the session starts.

Battery samples are the distinct (current, voltage) readings of the measure phase — BatteryManager
refreshes about once a second, so the per-frame power_w column repeats each reading ~60 times.
DELTA_W = 0.4 W is about three times the within-job robust sigma of a clean Poco X6 Pro job
(0.09-0.14 W). The constants were calibrated on the 2026-09-09 .. 2026-09-19 Poco sessions and are
frozen from there on (docs/energy-rejection-rule.md); sessions after that date are judged blind.

Usage: tools/energy_rule.py results/android/NeonSwarmResults [more roots ...]   (std-lib only)
Prints one line per energy launch with both statistics and the verdict.

Long launches (addendum 2026-10-26, docs/energy-rejection-rule.md): a §5.3 sweep launch (15 jobs, ~22 min) or a §7
scheduled session (one job, 25-50 min, k stepping every 60 s) holds many constant workloads, and the whole-job test
above trips on the schedule itself. For those the same E1 is applied per unit = a maximal run of measure frames with
constant (light_loop, mode), and a tripped unit is left out of energy (never the whole launch); E2 compares the PRIMERs
of all launches given as one slot. Usage: tools/energy_rule.py --units <run dirs of one slot ...>"""
import csv, json, os, statistics, sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import need_data  # noqa: E402

DELTA_W = 0.4
RUN_SAMPLES = 5
TOTAL_SAMPLES = 8
SESSION_GAP_S = 900
MIN_SAMPLES = 5        # fewer battery samples than this in a job: no verdict from that job


def battery_samples(frames_csv):
    """Distinct battery readings of the measure phase, in watts."""
    out, last = [], None
    with open(frames_csv, newline="") as f:
        for x in csv.DictReader(f):
            if x.get("phase") != "measure" or not x.get("power_w"): continue
            k = (x.get("battery_current_ma"), x.get("battery_voltage_mv"))
            if k != last: out.append(float(x["power_w"])); last = k
    return out


def units(frames_csv):
    """The constant workloads of a job: [(light_loop, mode, first frame, last frame, battery samples)] in order."""
    out, last, key = [], None, None
    with open(frames_csv, newline="") as f:
        for x in csv.DictReader(f):
            if x.get("phase") != "measure" or not x.get("power_w"): continue
            k = (x.get("light_loop", ""), x.get("mode", ""))
            if k != key: out.append([k[0], k[1], int(x["frame"]), int(x["frame"]), []]); key, last = k, None
            out[-1][3] = int(x["frame"])
            r = (x.get("battery_current_ma"), x.get("battery_voltage_mv"))
            if r != last: out[-1][4].append(float(x["power_w"])); last = r
    return out


def tripped_frames(frames_csv):
    """(frame numbers to leave out of energy, units, tripped units): every unit that trips E1 or has fewer than
    MIN_SAMPLES battery samples."""
    us = units(frames_csv); bad, n_bad = set(), 0
    for k, m, a, b, v in us:
        if len(v) < MIN_SAMPLES: bad.update(range(a, b + 1)); continue
        _, total, longest = burst_stats(v)
        if longest >= RUN_SAMPLES or total >= TOTAL_SAMPLES: bad.update(range(a, b + 1)); n_bad += 1
    return bad, len(us), n_bad


def burst_stats(v):
    """(median, samples above median + DELTA_W, longest consecutive run of them)."""
    med = statistics.median(v)
    total = longest = cur = 0
    for p in v:
        cur = cur + 1 if p > med + DELTA_W else 0
        total += cur > 0; longest = max(longest, cur)
    return med, total, longest


def _started(run_dir, jobs):
    for j in jobs:
        try: return datetime.fromisoformat(json.load(open(os.path.join(run_dir, j, "summary.json")))["startedAt"].replace("Z", "+00:00"))
        except Exception: pass
    return None


def evaluate(root):
    """{runId: {"energy": bool, "reasons": [...], "jobs": {job: (median, total, longest)}, "primer": median|None}}
    for every launch under root. `reasons` is empty for a launch that passes (or is not an energy launch)."""
    launches = {}
    for run in sorted(os.listdir(root)):
        rd = os.path.join(root, run)
        if not os.path.isdir(rd): continue
        try: manifest = json.load(open(os.path.join(rd, "run.json")))
        except Exception: manifest = {}
        jobs = sorted(j for j in os.listdir(rd) if os.path.exists(os.path.join(rd, j, "frames.csv")))
        L = {"energy": bool(manifest.get("energySession")), "reasons": [], "jobs": {}, "primer": None,
             "device": manifest.get("device"), "start": _started(rd, jobs), "manual": manifest.get("rejected")}
        launches[run] = L
        if not L["energy"]: continue
        need_data.need_frames([rd])      # an energy launch without its battery readings must not pass
        # DA-20261205-1 F07 (as CC-20261128-1 B4 / -2 M5 in main_units): a charger launch or a manually rejected launch
        # never sets an E2 session reference; it is still evaluated and reported
        states = []
        for j in jobs:   # CC-20261205-2 F1: an unreadable state counts as not on battery
            try: states.append((json.load(open(os.path.join(rd, j, "summary.json"))).get("stateStart") or {}).get("batteryState"))
            except Exception: states.append(None)
        L["battery"] = bool(states) and all(str(st).lower() == "unplugged" for st in states)
        for j in jobs:
            v = battery_samples(os.path.join(rd, j, "frames.csv"))
            if len(v) < MIN_SAMPLES: continue
            med, total, longest = burst_stats(v)
            if j.split("-", 1)[-1] == "PRIMER": L["primer"] = med; continue
            L["jobs"][j] = (med, total, longest)
            if longest >= RUN_SAMPLES or total >= TOTAL_SAMPLES:
                L["reasons"].append(f"E1 burst in {j}: {total} samples above median+{DELTA_W} W, longest run {longest}")
    # E2: group energy launches into sessions, compare each PRIMER with the session minimum
    sessions, prev = [], None
    for run, L in sorted(launches.items(), key=lambda kv: (kv[1]["start"] is None, kv[1]["start"] or 0)):
        if not L["energy"] or L["start"] is None: continue
        if prev and (L["start"] - prev).total_seconds() <= SESSION_GAP_S: sessions[-1].append(run)
        else: sessions.append([run])
        prev = L["start"]
    for runs in sessions:
        primers = [launches[r]["primer"] for r in runs if launches[r]["primer"] is not None
                   and launches[r].get("battery") and not launches[r]["manual"]]
        if not primers: continue
        ref = min(primers)
        for r in runs:
            launches[r]["session"] = runs[0]
            p = launches[r]["primer"]
            if p is not None and p > ref + DELTA_W:
                launches[r]["reasons"].append(f"E2 level: PRIMER median {p:.2f} W vs session minimum {ref:.2f} W")
    return launches


def main_units(run_dirs):
    """Per-unit E1 + slot-wide E2 for long launches (addendum 2026-10-26)."""
    primers = {}
    if not run_dirs: need_data.stop("--units needs the run folders of one slot")
    need_data.need_frames(run_dirs)
    for rd in run_dirs:
        rd = rd.rstrip("/")
        # CC-20261128-1 B4: only battery energy launches enter (a charger launch's PRIMER would set the E2 reference)
        try: man = json.load(open(os.path.join(rd, "run.json")))
        except Exception: man = {}
        states = []   # CC-20261205-2 F1: every job folder (frames.csv) needs a readable unplugged state
        for j in sorted(j for j in os.listdir(rd) if os.path.exists(os.path.join(rd, j, "frames.csv"))):
            try: states.append((json.load(open(os.path.join(rd, j, "summary.json"))).get("stateStart") or {}).get("batteryState"))
            except Exception: states.append(None)
        if not man.get("energySession") or not states or any(str(st).lower() != "unplugged" for st in states):
            print(f"{os.path.basename(rd)}  SKIPPED: not a battery energy launch (energySession={man.get('energySession')}, states {sorted(set(map(str, states)))})")
            continue
        if man.get("rejected"):   # CC-20261128-2 M5: a rejected launch never sets the E2 reference
            print(f"{os.path.basename(rd)}  SKIPPED: marked rejected in run.json ({str(man['rejected'])[:60]}); stays rejected"); continue
        jobs = sorted(j for j in os.listdir(rd) if os.path.exists(os.path.join(rd, j, "frames.csv")))
        for j in jobs:
            f = os.path.join(rd, j, "frames.csv")
            if j.split("-", 1)[-1] == "PRIMER":
                v = battery_samples(f)
                if len(v) >= MIN_SAMPLES: primers[rd] = statistics.median(v)
                continue
            bad, n, n_bad = tripped_frames(f)
            us = [u for u in units(f)]
            worst = [f"k{k} {m} {burst_stats(v)[1]}/{burst_stats(v)[2]}" for k, m, a, b, v in us
                     if len(v) >= MIN_SAMPLES and (burst_stats(v)[2] >= RUN_SAMPLES or burst_stats(v)[1] >= TOTAL_SAMPLES)]
            print(f"{os.path.basename(rd)}  {j[:44]:<44} units {n:>3}  E1 tripped {n_bad:>2}  {'; '.join(worst)}")
    if primers:
        ref = min(primers.values())
        for rd, p in primers.items():
            verdict = f"E2 DROP energy (> {ref:.2f} + {DELTA_W} W)" if p > ref + DELTA_W else "ok"
            print(f"{os.path.basename(rd)}  PRIMER {p:.2f} W  {verdict}")


def main(argv):
    if argv and argv[0] == "--units":
        return main_units(argv[1:])
    for root in argv or ["results/android/NeonSwarmResults"]:
        need_data.need_dirs([root]); verdicts = evaluate(root)
        if not any(L["energy"] for L in verdicts.values()): need_data.stop(f"no energy launch (run.json with energySession) in {root}")
        print(f"{'launch':<22}{'session':<22}{'primer':>7}  {'worst job (total/longest)':<34}{'rule':<8}{'manual':<10}why")
        for run, L in verdicts.items():
            if not L["energy"]: continue
            worst = max(L["jobs"].items(), key=lambda kv: (kv[1][2], kv[1][1]), default=None)
            w = f"{worst[0][:24]} {worst[1][1]}/{worst[1][2]}" if worst else "-"
            prim = f"{L['primer']:.2f}" if L["primer"] is not None else "-"
            print(f"{run:<22}{L.get('session', '-'):<22}{prim:>7}  {w:<34}{'REJECT' if L['reasons'] else ('no-batt' if not L.get('battery') else 'ok'):<8}"
                  f"{'rejected' if L['manual'] else '-':<10}{'; '.join(L['reasons'])}")


if __name__ == "__main__":
    main(sys.argv[1:])
