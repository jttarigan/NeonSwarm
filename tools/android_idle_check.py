#!/usr/bin/env python3
"""Measures the phone's idle background drain and refuses a contaminated energy session.

Energy runs compare whole-device power between benchmark variants, so any app doing work in the
background adds a variable offset to every sample. On 2026-09-15 a Google Photos backup ran through a
whole session and added ~1 W, inflating every variant and turning the repeat spread bimodal; the
contamination was only visible because the identical PRIMER job varied by 0.8 W between repeats.

This tool resets the battery accounting, idles for a while with the benchmark not running, then reads
per-app drain. Apps that are expected to be busy are exempt: the benchmark itself (it is not running
here, but it may appear from an earlier session), the launcher (it draws the home screen we are
staring at) and platform UIDs below 10000 (system, root, adb shell — our own thermal sampler lives
here). Anything else above the threshold aborts the session.

Usage: android_idle_check.py --adb <path> [--seconds 60] [--max-mah-per-min 0.3]
                             [--exempt com.foo,com.bar] [--out idle.json]
Exit: 0 = quiet enough, 1 = contaminated (the caller may override with FORCE=1), 2 = could not measure.
Honours ANDROID_SERIAL like adb itself. std-lib only.
"""
import argparse, json, re, subprocess, sys, time

EXEMPT_PREFIXES = ("com.mi.android.globallauncher", "com.android.launcher")
UID_LINE = re.compile(r"^\s*UID (u0a\d+|\d+):\s*([0-9.]+)")


class Unreadable(Exception):
    pass


def sh(adb, *args, timeout=60):
    # CC-20261128-1 m1: an adb failure is "could not measure" (exit 2), never an empty = clean reading
    try:
        out = subprocess.run([adb, "shell", *args], capture_output=True, text=True, timeout=timeout)
    except (subprocess.SubprocessError, OSError) as e:
        raise Unreadable(str(e))
    if out.returncode != 0:
        raise Unreadable(f"adb shell {' '.join(args)} returned {out.returncode}")
    return out.stdout.replace("\r", "")


def packages_by_uid(adb):
    """uid -> package name, from one `pm list packages -U` call."""
    m = {}
    for line in sh(adb, "pm", "list", "packages", "-U").splitlines():
        p = re.match(r"package:(\S+)\s+uid:(\d+)", line.strip())
        if p:
            m.setdefault(int(p.group(2)), p.group(1))
    return m


def drain_by_uid(adb):
    """uid label -> mAh, from the 'Estimated power use' block."""
    text = sh(adb, "dumpsys", "batterystats", "--charged", timeout=120)
    if "Estimated power use" not in text:
        raise Unreadable("batterystats has no 'Estimated power use' block")
    out, inside = {}, False
    for line in text.splitlines():
        if "Estimated power use" in line:
            inside = True
            continue
        if inside and re.match(r"^\s*All partial wake locks", line):
            break
        if inside:
            m = UID_LINE.match(line)
            if m:
                out[m.group(1)] = float(m.group(2))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--adb", required=True)
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--max-mah-per-min", type=float, default=0.3)
    ap.add_argument("--exempt", default="")
    ap.add_argument("--out")
    a = ap.parse_args()

    exempt = tuple(x for x in a.exempt.split(",") if x) + EXEMPT_PREFIXES
    try:
        sh(a.adb, "dumpsys", "batterystats", "--reset")
    except Exception as e:
        print(f"idle check: cannot reach the phone ({e})", file=sys.stderr)
        if a.out:   # CC-20261128-2 m3
            json.dump({"clean": None, "error": str(e), "seconds": a.seconds}, open(a.out, "w"), indent=2)
        return 2
    print(f"idle check: battery accounting reset, idling {a.seconds}s (benchmark not running) …")
    time.sleep(a.seconds)

    try:
        pkgs = packages_by_uid(a.adb); drain = drain_by_uid(a.adb)
    except Unreadable as e:
        print(f"idle check: could not measure ({e})", file=sys.stderr)
        if a.out:
            json.dump({"clean": None, "error": str(e), "seconds": a.seconds}, open(a.out, "w"), indent=2)
        return 2
    minutes = a.seconds / 60.0
    offenders, everything = [], []
    for label, mah in drain.items():
        rate = mah / minutes
        if label.startswith("u0a"):
            uid = 10000 + int(label[3:])
            name = pkgs.get(uid, label)
            platform = False
        else:
            uid, name, platform = int(label), {"0": "root", "1000": "system", "2000": "adb shell"}.get(label, label), True
        row = {"uid": label, "package": name, "mAh": mah, "mAhPerMin": round(rate, 3)}
        everything.append(row)
        if not platform and not name.startswith(exempt) and rate > a.max_mah_per_min:
            offenders.append(row)

    everything.sort(key=lambda r: -r["mAh"])
    result = {"idleSeconds": a.seconds, "maxMahPerMin": a.max_mah_per_min,
              "clean": not offenders, "offenders": offenders, "consumers": everything[:10]}
    if a.out:
        json.dump(result, open(a.out, "w"), indent=2)

    if offenders:
        print("idle check: BACKGROUND ACTIVITY would contaminate this energy session:")
        for r in offenders:
            print(f"  {r['package']}: {r['mAhPerMin']:.2f} mAh/min (limit {a.max_mah_per_min})")
        print("  pause it (Photos/Drive backup, app updates, sync), or re-run with FORCE=1 to measure anyway.")
        return 1
    top = ", ".join(f"{r['package'].split('.')[-1]} {r['mAhPerMin']:.2f}" for r in everything[:3])
    print(f"idle check: quiet enough ({top} mAh/min)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
