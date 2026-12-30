#!/usr/bin/env python3
"""F12 (RE-20261201-1, revision plan of 2026-12-01, item F12): per-launch facts behind the MetalFX statements (abstract
"2.2-2.4x our GPU time on the A19 Pro"; s5 MetalFX paragraph; Table S8 iPhone 12 row).

For every job of the given launch folders (default: the three iPhone 12 launches of 2026-10-02 and the iPhone 17 Pro
Max 30->60 launches of 2026-10-07 plus the profiled 2026-10-17 launch) it prints: device, test, mode/model, build
commit (summary.json build.gitSha, dirty flag), whether -fgProfile was passed (run.json launchArgs) and whether the
job wrote per-pass spans (summary frameGenBackend.gpuProfileMs), late presented intervals by the iOS rule of
tools/ks_reanalysis.py analyse() (presented_interval_ms > 1.5 periods, measure phase), sim speed (analyse()),
gpu/rf p50 (tools/summarize.py definition: GPU ms of the rendered frame's draw + the draws until the next rendered
frame, measure phase, pairs with a missing gpu_ms dropped) and the NPU p50 (summary measure.fgMs.p50).
Std-lib only.  python3 tools/f12_metalfx_launches.py [--json out.json] [launch dirs...]
"""
import argparse, csv, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from ks_reanalysis import analyse, pct  # noqa: E402

R = os.path.join(ROOT, "results/ios/NeonSwarmResults")
DEFAULT = ["2026-10-02T07-34-47", "2026-10-02T08-13-15", "2026-10-02T08-19-25",
           "2026-10-07T16-47-09", "2026-10-07T16-50-48", "2026-10-07T16-54-26", "2026-10-17T05-22-27"]


def gpu_rf(frames_csv):
    rows = [r for r in csv.DictReader(open(frames_csv, newline="")) if r["phase"] == "measure"]
    pairs, acc = [], None
    for r in rows:
        if r["rendered"] == "1":
            if acc is not None: pairs.append(acc)
            acc = 0.0
        if acc is not None: acc = acc + float(r["gpu_ms"]) if r["gpu_ms"] else None
    return pct(pairs, 50) if pairs else None, len(pairs)


def main():
    ap = argparse.ArgumentParser(description=__doc__); ap.add_argument("--json"); ap.add_argument("launches", nargs="*")
    a = ap.parse_args()
    out = []
    for L in a.launches or DEFAULT:
        ld = L if os.path.isdir(L) else os.path.join(R, L)
        run = json.load(open(os.path.join(ld, "run.json")))
        args = run.get("launchArgs") or []
        prof = "-fgProfile" in args and args[args.index("-fgProfile") + 1] == "1"
        for d in sorted(os.listdir(ld)):
            j = os.path.join(ld, d)
            if not os.path.exists(os.path.join(j, "summary.json")) or d.startswith("00-PRIMER"): continue
            s = json.load(open(os.path.join(j, "summary.json")))
            an = analyse(j) or {}
            b = s.get("build") or {}
            rf, npairs = gpu_rf(os.path.join(j, "frames.csv"))
            fgb = s.get("frameGenBackend") or {}
            out.append({"launch": os.path.basename(ld), "job": d, "device": (s.get("device") or {}).get("modelIdentifier"),
                        "mode": s.get("frameGenMode"), "model": s.get("frameGenModel"),
                        "pipeline": s.get("frameGenPipeline"), "presentRateHz": s.get("presentRateHz"),
                        "gitSha": (b.get("gitSha") or "")[:7], "gitDirty": b.get("gitDirty"), "fgProfileArg": prof,
                        "gpuProfileMsWritten": "gpuProfileMs" in fgb, "late": an.get("late"), "lateN": an.get("lateN"),
                        "noSignal": an.get("noSignal"), "simSpeed": an.get("simSpeed"), "gpuRfP50": rf, "pairs": npairs,
                        "npuP50": ((s.get("measure") or {}).get("fgMs") or {}).get("p50"),
                        "generated": (s.get("measure") or {}).get("generatedFrames")})
    hdr = f"{'launch':<20}{'job':<34}{'dev':<11}{'mode':<8}{'model':<7}{'sha':<8}{'prof':<9}{'late':>10}{'speed':>7}{'gpu/rf':>8}{'npu':>7}"
    print(hdr)
    for r in out:
        print(f"{r['launch']:<20}{r['job']:<34}{r['device'] or '-':<11}{r['mode'] or '-':<8}{(r['model'] or '-')[:6]:<7}"
              f"{r['gitSha'] + ('!' if r['gitDirty'] else ''):<8}{('arg' if r['fgProfileArg'] else '-') + ('+spans' if r['gpuProfileMsWritten'] else ''):<9}"
              f"{str(r['late']) + '/' + str(r['lateN']):>10}{(r['simSpeed'] or float('nan')):>7.3f}{(r['gpuRfP50'] or float('nan')):>8.2f}"
              f"{(r['npuP50'] if r['npuP50'] is not None else float('nan')):>7.2f}")
    if a.json: json.dump(out, open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
