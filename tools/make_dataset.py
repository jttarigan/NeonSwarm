#!/usr/bin/env python3
"""Generates a ground-truth capture dataset on the iOS Simulator (format: docs/ARCHITECTURE.md, capture v2).

Every capture is one lockstep job: 60 Hz rendered frames with colour PNG + aux planes (motion, age,
overlap, class, remaining lifetime). Captures are deterministic, so a dataset is fully described by its
plan: (enemy preset, particle preset, motion preset, seed, warm-up) per capture. Splits are by SEED, so no
frame of one split can appear in another; the test split uses the benchmark seed 12345, i.e. the content
the on-device timing/energy jobs show.

Usage: tools/make_dataset.py <name> [--plan pilot|full] [--frames 300] [--sim "iPhone 17"] [--dry-run]
       (build + install the app first: tools/ios_sim_run.sh)
Output: datasets/<name>/<split>/<testId>/{capture/, config.json, summary.json} + datasets/<name>/manifest.json
        (datasets/ is git-ignored; the plan and the git commit in the manifest reproduce it byte for byte).
Simulator frames come from the Mac's GPU: fine for training, but captures quoted in the paper as a
device's output must be re-captured on that device. std-lib only."""
import argparse, json, os, shutil, subprocess, sys, time

BUNDLE = "com.neonswarm.research"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MOTIONS = ["SLOW", "MEDIUM", "FAST", "EXTREME"]
WARMUPS = [5, 25, 45]          # seconds into the 65 s benchmark window; cycled so captures cover early/mid/late game

def plan(kind):
    """[(split, enemy, particle, motion, seed, warmup)]"""
    out, k = [], 0
    def add(split, e, p, m, seed):
        nonlocal k
        out.append((split, e, p, m, seed, WARMUPS[k % len(WARMUPS)])); k += 1
    train_presets = [("S1", "P1"), ("S2", "P2"), ("S3", "P3"), ("S2", "P4")]
    train_seeds = [101] if kind == "pilot" else [101, 202, 404]
    for seed in train_seeds:
        for e, p in train_presets:
            for m in MOTIONS: add("train", e, p, m, seed)
    for m in MOTIONS: add("val", "S2", "P2", m, 303)
    for m in MOTIONS: add("test", "S2", "P2", m, 12345)
    add("test", "S3", "P3", "MEDIUM", 12345)
    return out

def config(e, p, m, seed, warmup, frames):
    test_id = f"CAP-{e}{p}-{m}-s{seed}-w{warmup}"
    return test_id, {"testId": test_id, "seed": seed, "warmupSeconds": warmup, "durationSeconds": max(1, round(frames / 60)),
                     "renderWidth": 720, "renderHeight": 1280, "renderRateHz": 60, "presentRateHz": 60, "frameGenMode": "NONE",
                     "autopilotMode": "WAYPOINTS", "playerInvulnerable": 1, "enemyPreset": e, "particlePreset": p,
                     "motionPreset": m, "captureFrames": frames}

def sh(*a): return subprocess.run(a, capture_output=True, text=True)

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name"); ap.add_argument("--plan", default="pilot", choices=["pilot", "full"])
    ap.add_argument("--frames", type=int, default=300); ap.add_argument("--sim", default="iPhone 17"); ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    jobs = plan(a.plan)
    print(f"{len(jobs)} captures x {a.frames} frames = {len(jobs) * a.frames} frames (~{len(jobs) * a.frames * 0.75 / 1024:.1f} GB)")
    if a.dry_run:
        for j in jobs: print(" ", j[0], config(*j[1:], a.frames)[0])
        return
    out_root = os.path.join(ROOT, "datasets", a.name); os.makedirs(out_root, exist_ok=True)
    sh("xcrun", "simctl", "boot", a.sim)
    data = sh("xcrun", "simctl", "get_app_container", a.sim, BUNDLE, "data").stdout.strip()
    if not data: sys.exit("app not installed on the simulator — run tools/ios_sim_run.sh first")
    cfg_dir = os.path.join(data, "Documents", "configs"); os.makedirs(cfg_dir, exist_ok=True)
    results = os.path.join(data, "Documents", "NeonSwarmResults")
    git = sh("git", "-C", ROOT, "rev-parse", "HEAD").stdout.strip()
    dirty = bool(sh("git", "-C", ROOT, "status", "--porcelain", "--untracked-files=no").stdout.strip())
    manifest = {"name": a.name, "plan": a.plan, "framesPerCapture": a.frames, "gitSha": git, "gitDirty": dirty,
                "source": f"iOS Simulator ({a.sim})", "splitRule": "by seed", "captures": []}
    for n, (split, e, p, m, seed, warmup) in enumerate(jobs):
        test_id, cfg = config(e, p, m, seed, warmup, a.frames)
        dest = os.path.join(out_root, split, test_id)
        if os.path.exists(os.path.join(dest, "capture", "capture.json")):
            print(f"[{n + 1}/{len(jobs)}] {test_id}: already there"); ok = True
        else:
            json.dump(cfg, open(os.path.join(cfg_dir, f"bench-{test_id}.json"), "w"), indent=2)
            before = set(os.listdir(results)) if os.path.isdir(results) else set()
            sh("xcrun", "simctl", "terminate", a.sim, BUNDLE)
            sh("xcrun", "simctl", "launch", a.sim, BUNDLE, "-benchmark", test_id, "-exitWhenDone", "1")
            t0 = time.time(); job = None; ok = False
            while time.time() - t0 < 900:      # one process per capture: a crash costs one capture, not the suite
                time.sleep(2)
                new = sorted(set(os.listdir(results)) - before) if os.path.isdir(results) else []
                if new:
                    job = os.path.join(results, new[-1], f"00-{test_id}")
                    if os.path.exists(os.path.join(job, "summary.json")) and os.path.exists(os.path.join(job, "capture", "capture.json")): ok = True; break
            if ok:
                cap = json.load(open(os.path.join(job, "capture", "capture.json")))
                ok = cap.get("frames_written") == a.frames and cap.get("write_errors") == 0
            if ok:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.move(job, dest); shutil.rmtree(os.path.dirname(job), ignore_errors=True)
            print(f"[{n + 1}/{len(jobs)}] {test_id}: {'ok' if ok else 'FAILED'} ({time.time() - t0:.0f} s)", flush=True)
            os.remove(os.path.join(cfg_dir, f"bench-{test_id}.json"))
        s = json.load(open(os.path.join(dest, "summary.json"))) if ok else {}
        manifest["captures"].append({"split": split, "testId": test_id, "seed": seed, "warmupSeconds": warmup, "enemyPreset": e,
                                     "particlePreset": p, "motionPreset": m, "ok": ok, "eventHash": s.get("eventHash"),
                                     "path": os.path.relpath(dest, out_root) if ok else None})
        json.dump(manifest, open(os.path.join(out_root, "manifest.json"), "w"), indent=2)
    sh("xcrun", "simctl", "terminate", a.sim, BUNDLE)
    bad = [c["testId"] for c in manifest["captures"] if not c["ok"]]
    print(f"done: {len(jobs) - len(bad)}/{len(jobs)} captures in {out_root}" + (f"; FAILED: {bad}" if bad else ""))
    sys.exit(1 if bad else 0)

if __name__ == "__main__":
    main()
