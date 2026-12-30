#!/usr/bin/env python3
"""KS R4: display-level pacing per job from SurfaceFlinger's FrameTimeline, next to the app's callback pacing.

Reads the `actual_frame_timeline_slice` rows of our layer from a Perfetto trace recorded with FRAMETIMELINE=1
(tools/android_gpufreq_trace.sh), converts each surface frame's end (= its actual present) to wall clock
(`to_realtime`, the clock of summary.json startedAt) and cuts it to each job's measure window, trimmed by 1 s at both
ends because startedAt has 1 s resolution. Per job it prints:
  coverage   display frames / expected frames (window × present rate); "usable" needs >= 95 % (protocol R4)
  late       display intervals > 1.5 periods, % — beside the callback late % from frames.csv (long_frame)
  p50/p99    display interval ms; present_type counts (On-time / Late / Dropped / other)
  verdict    proxy validated for this job if |display late % - callback late %| <= 1.0 pp (protocol R4)
Usage: tools/frametimeline_by_job.py <trace.pftrace> <run dir> [<run dir> ...]   [LAYER=<substring>, default neonswarm]
"""
import collections, csv, os, statistics, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gpufreq_by_job import TP, measure_window  # noqa: E402


def submitted_in_window(job_dir, s, a, b):
    """CC-20261130-1 B2: frames the app submitted (measure phase, presented) with wall time in [a, b] epoch s. Coverage
    = display frames / this count, as the protocol says ("our layer's frames carry a present time"); before, the
    denominator was (b - a) x presentRateHz, so a job below real time could never reach 95 % on a complete trace."""
    import datetime as _dt
    t0 = _dt.datetime.strptime(s["startedAt"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=_dt.timezone.utc).timestamp()
    n = 0
    with open(os.path.join(job_dir, "frames.csv")) as fh:
        for r in csv.DictReader(fh):
            if r["phase"] != "measure" or r.get("presented", "1") == "0": continue
            try: w = t0 + float(r["wall_s"])
            except (TypeError, ValueError): continue
            if a <= w <= b: n += 1
    return n

LAYER = os.environ.get("LAYER", "neonswarm")
QUERY = ("select to_realtime(a.ts + a.dur), a.present_type, a.jank_type from actual_frame_timeline_slice a "
         "where a.layer_name like '%" + LAYER + "%' and a.dur > 0 and a.present_type != 'Dropped Frame' order by a.ts + a.dur;\n")
# Fallback (2026-11-25): our Vulkan swapchain gets no per-layer surface frames (no Choreographer vsync id), so use
# SurfaceFlinger's display frames (layer_name NULL): one per composition = per present of the full-screen game while
# nothing else on screen changes. Coverage then reads "display frames / expected".
# CC-20261128-1 M4: only frames that reached the panel (dur > 0: a slice unfinished at trace stop has dur -1; a
# 'Dropped Frame' was never presented), in order of their present time.
QUERY_DISPLAY = ("select to_realtime(a.ts + a.dur), a.present_type, a.jank_type from actual_frame_timeline_slice a "
                 "where a.layer_name is null and a.dur > 0 and a.present_type != 'Dropped Frame' order by a.ts + a.dur;\n")


def frames(trace, query=QUERY):
    with tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False) as q:
        q.write(query)
    try:
        out = subprocess.run([TP, "-q", q.name, trace], capture_output=True, text=True, check=True).stdout
    finally:
        os.unlink(q.name)
    ev = []
    for line in out.splitlines():
        if line and line[0].isdigit():
            p = line.split(",")
            ev.append((int(p[0]) / 1e9, p[1].strip('"') if len(p) > 1 else "", p[2].strip('"') if len(p) > 2 else ""))
    return ev


def pct(v, q):
    v = sorted(v); i = q / 100 * (len(v) - 1); lo = int(i); hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (i - lo)


def main():
    if len(sys.argv) < 3:
        print(__doc__.strip()); sys.exit(2)
    ev = frames(sys.argv[1])
    print(f"FrameTimeline surface frames of layer *{LAYER}*: {len(ev)}")
    if len(ev) < 1000 or os.environ.get("DISPLAY_FRAMES") == "1":
        ev = frames(sys.argv[1], QUERY_DISPLAY)
        print(f"using SurfaceFlinger display frames instead (layer NULL): {len(ev)}")
    if not ev:
        print("none: FrameTimeline not recorded"); sys.exit(1)
    print("job | coverage | display late % | callback late % | diff pp | p50 / p99 ms | present types | verdict")
    for rd in sys.argv[2:]:
        for j in sorted(d for d in os.listdir(rd) if d[:2].isdigit() and "PRIMER" not in d and os.path.isdir(os.path.join(rd, d))):
            jd = os.path.join(rd, j)
            win, s = measure_window(jd)
            if not win: continue
            a, b = win[0] + 1.0, win[1] - 1.0
            period = 1000.0 / float(s.get("presentRateHz") or 60)
            sel = [e for e in ev if a <= e[0] <= b]
            ints = [(y[0] - x[0]) * 1000 for x, y in zip(sel, sel[1:])]
            rows = [r for r in csv.DictReader(open(os.path.join(jd, "frames.csv"))) if r["phase"] == "measure"]
            cb = 100.0 * sum(r.get("long_frame") == "1" for r in rows) / len(rows) if rows else float("nan")
            n_sub = submitted_in_window(jd, s, a, b)
            cov = 100.0 * len(sel) / n_sub if n_sub else 0
            if not ints:
                print(f"{os.path.basename(rd)}/{j} | {cov:.0f} % | – | {cb:.2f} | – | – | – | no frames"); continue
            late = 100.0 * sum(i > 1.5 * period for i in ints) / len(ints)
            types = collections.Counter(e[1] for e in sel)
            verdict = "UNUSABLE (coverage)" if cov < 95 else ("validated" if abs(late - cb) <= 1.0 else "NOT validated")
            print(f"{os.path.basename(rd)}/{j} | {cov:.0f} % | {late:.2f} | {cb:.2f} | {late - cb:+.2f} | "
                  f"{statistics.median(ints):.2f} / {pct(ints, 99):.2f} | {dict(types.most_common(4))} | {verdict}")


if __name__ == "__main__":
    main()
