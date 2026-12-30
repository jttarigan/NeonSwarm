#!/usr/bin/env python3
"""Aggregates repeated benchmark runs per test: N, median and min-max of the headline metrics.
Usage: tools/aggregate.py results/ios/NeonSwarmResults [more roots ...]   (std-lib only)
       tools/aggregate.py --runs 2026-09-08T04-47-28,2026-09-09T05-10-00 results/ios/NeonSwarmResults
Every <root>/<runId>/<nn-testId>/summary.json is one sample. PRIMER jobs (the throw-away first job
tools/*_run.sh prepend) are skipped, and so is any launch marked rejected in its run.json. Energy
A job whose summary lists an interruption in its measure
phase (app lost focus, surface lost, charger change …) is dropped and reported on stderr. Energy
launches (run.json energySession) must also pass the burst-rejection rule of tools/energy_rule.py,
which reads their frames.csv; --no-energy-rule switches that off. Rows split by frame-generation
variant (run.json fgAblation / fgPreference / fgBurst / fgDevice), so a copies-only FG job never pools with a
real one. Apart from the rule nothing is recomputed: values are the per-run summary.json statistics
(power = the job's mean battery power, only meaningful for launches on battery). Percentile rule and
definitions are in each summary's notes. Samples from different git commits or dirty builds are
reported, not merged silently: the table shows the set of commits behind each row."""
import json, os, statistics, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import energy_rule, need_data

def load(roots, only_runs, rejected, use_rule=True):
    rows = []
    for root in roots:
        need_data.need_dirs([root])
        launches = [r for r in sorted(os.listdir(root)) if os.path.isdir(os.path.join(root, r)) and need_data.job_dirs(os.path.join(root, r))]
        if not launches: need_data.stop(f"no <run id>/<job>/summary.json in {root}")
        if not any(os.path.exists(os.path.join(root, r, "run.json")) for r in launches):
            need_data.stop(f"no launch in {root} has its run.json, so rejected launches could not be left out")
        verdicts = energy_rule.evaluate(root) if use_rule else {}
        for run in sorted(os.listdir(root)):
            if only_runs and run not in only_runs: continue
            rd = os.path.join(root, run)
            if not os.path.isdir(rd): continue
            manifest = {}
            mp = os.path.join(rd, "run.json")
            if os.path.exists(mp):
                try: manifest = json.load(open(mp))
                except Exception: pass
            if manifest.get("rejected"):          # a run marked unusable stays on disk but never pools
                rejected.append((run, manifest["rejected"]))
                continue
            if verdicts.get(run, {}).get("reasons"):      # energy launch that fails the burst-rejection rule
                rejected.append((run, "energy rule — " + "; ".join(verdicts[run]["reasons"])))
                continue
            for job in sorted(os.listdir(rd)):
                sp = os.path.join(rd, job, "summary.json")
                if not os.path.exists(sp): continue
                s = json.load(open(sp))
                if s["testId"] == "PRIMER": continue
                hit = [i["kind"] for i in s.get("interruptions") or [] if i.get("phase") == "measure"]
                if hit: rejected.append((f"{run}/{job}", "interrupted in the measure phase — " + ",".join(hit))); continue
                s["_run"] = run; s["_manifest"] = manifest
                rows.append(s)
    return rows

def stat(vals):
    v = [x for x in vals if x is not None]
    if not v: return "-"
    if len(v) == 1: return f"{v[0]:.2f}"
    return f"{statistics.median(v):.2f} [{min(v):.2f}-{max(v):.2f}]"

def power(ss):
    """Mean battery power of the jobs that ran on battery, with its own n — plugged-in launches carry no usable power."""
    v = [(s["measure"].get("powerW") or {}).get("mean") for s in ss if (s.get("stateStart") or {}).get("batteryState") == "unplugged"]
    v = [x for x in v if x is not None]
    return f"{stat(v)} ({len(v)})" if v else "-"

def variant(manifest):
    """Frame-generation variant of a launch: '-' for the default, else e.g. 'copies' or 'lowpower,burst=false'."""
    v = [str(manifest[k]) if k != "fgBurst" else f"burst={manifest[k]}" for k in ("fgAblation", "fgPreference", "fgBurst", "fgDevice") if manifest.get(k)]
    return ",".join(v) or "-"

def main(argv):
    only, use_rule = None, True
    if "--no-energy-rule" in argv: use_rule = False; argv = [a for a in argv if a != "--no-energy-rule"]
    if argv[:1] == ["--runs"]: only = set(argv[1].split(",")); argv = argv[2:]
    rejected = []
    rows = load(argv or ["results"], only, rejected, use_rule)
    by = {}
    for s in rows: by.setdefault((s["device"]["modelIdentifier"], s["testId"], variant(s["_manifest"])), []).append(s)
    print(f"{'device':<14}{'test':<16}{'variant':<9}{'N':>3}  {'power W (n)':<24}{'gpu p50':<20}{'gpu p99':<20}{'cpu p50':<20}{'fg p50':<20}{'pres p99':<20}{'drops':>6}{'long':>5}  {'sim/f':<6}{'commits':<18}{'state'}")
    for (dev, test, var), ss in sorted(by.items()):
        g = lambda s, k, f="p50": ((s["measure"].get(k) or {}).get(f))
        commits = sorted({((s.get("build") or {}).get("gitSha") or "?")[:7] + ("!" if (s.get("build") or {}).get("gitDirty") else "") for s in ss})
        states = sorted({((s.get("stateStart") or {}).get("batteryState") or "?") for s in ss})
        lock = sorted({"lock" if any(str(n).startswith("LOCKSTEP") for n in s.get("notes", [])) else "wall" for s in ss})
        print(f"{dev[:13]:<14}{test:<16}{var[:8]:<9}{len(ss):>3}  {power(ss):<24}{stat([g(s,'gpuMs') for s in ss]):<20}{stat([g(s,'gpuMs','p99') for s in ss]):<20}"
              f"{stat([g(s,'cpuEncodeMs') for s in ss]):<20}{stat([g(s,'fgMs') for s in ss]):<20}{stat([g(s,'presentedIntervalMs','p99') for s in ss]):<20}"
              f"{sum(s['measure'].get('longPresentedFrames') or 0 for s in ss):>6}{sum(s['measure'].get('longFrames') or 0 for s in ss):>5}  {'/'.join(lock):<6}{','.join(commits)[:17]:<18}{','.join(states)}")
    for run, why in rejected:
        print(f"skipped {run}: {why}", file=sys.stderr)
    if not rows: need_data.stop("no samples found")

if __name__ == "__main__":
    main(sys.argv[1:])
