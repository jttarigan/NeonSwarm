#!/usr/bin/env python3
"""GPU clock per benchmark job from a Perfetto trace (recorded by tools/android_gpufreq_trace.sh).

Reads the `gpufreq` counter (ftrace power/gpu_frequency, kHz) through trace_processor, converts its timestamps to
the device's wall clock (`to_realtime`, the same clock as summary.json startedAt) and weights it over each job's
measure window (startedAt + frames.csv wall_s; startedAt has 1 s resolution, so the window is good to ±1 s of 60).
Prints one line per job: coverage, number of clock changes, time-weighted mean and median MHz, and the clock steps
that held the most time. The DRAM clock is not in the trace.
Usage: tools/gpufreq_by_job.py <trace.pftrace> <run dir> [<run dir> ...]
       TRACE_PROCESSOR=<path> overrides build/perfetto/trace_processor.
"""
import csv, datetime as dt, json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TP = os.environ.get("TRACE_PROCESSOR", os.path.join(ROOT, "build", "perfetto", "trace_processor"))
QUERY = ("select to_realtime(c.ts), c.value from counter c join counter_track t on c.track_id = t.id "
         "where t.name = 'gpufreq' order by c.ts;\n")


def gpufreq_events(trace):
    """[(epoch seconds, MHz)] of every GPU clock change in the trace."""
    with tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False) as q:
        q.write(QUERY)
    try:
        out = subprocess.run([TP, "-q", q.name, trace], capture_output=True, text=True, check=True).stdout
    finally:
        os.unlink(q.name)
    ev = []
    for line in out.splitlines():
        if line and line[0].isdigit():
            ts, v = line.split(",")[:2]
            ev.append((int(ts) / 1e9, float(v) / 1000.0))
    return ev


def measure_window(job_dir):
    """(start, end) epoch seconds of the job's measure phase, or None."""
    s = json.load(open(os.path.join(job_dir, "summary.json")))
    t0 = dt.datetime.strptime(s["startedAt"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
    with open(os.path.join(job_dir, "frames.csv")) as f:
        fr = [r for r in csv.DictReader(f) if r["phase"] == "measure"]
    if not fr:
        return None, s
    return (t0 + float(fr[0]["wall_s"]), t0 + float(fr[-1]["wall_s"])), s


def weighted(ev, a, b):
    """Time-weighted segments [(seconds, MHz)] of the clock step function inside [a, b]."""
    seg = []
    last_t = last_f = None
    for t, f in ev:
        if last_t is not None:
            lo, hi = max(a, last_t), min(b, t)
            if hi > lo:
                seg.append((hi - lo, last_f))
        last_t, last_f = t, f
    if last_t is not None and b > max(a, last_t):
        seg.append((b - max(a, last_t), last_f))
    return seg


def main():
    if len(sys.argv) < 3:
        print(__doc__.strip()); sys.exit(2)
    trace, run_dirs = sys.argv[1], sys.argv[2:]
    ev = gpufreq_events(trace)
    if not ev:
        print("no gpufreq counter in the trace (power/gpu_frequency not emitted on this device?)"); sys.exit(1)
    span = "%s-%sZ" % (dt.datetime.utcfromtimestamp(ev[0][0]).strftime("%H:%M:%S"),
                       dt.datetime.utcfromtimestamp(ev[-1][0]).strftime("%H:%M:%S"))
    print("gpufreq events: %d, trace span %s, %.0f-%.0f MHz" % (len(ev), span, min(f for _, f in ev), max(f for _, f in ev)))
    for rd in run_dirs:
        print(os.path.basename(rd.rstrip("/")))
        for j in sorted(d for d in os.listdir(rd) if d[:2].isdigit() and os.path.isdir(os.path.join(rd, d))):
            win, s = measure_window(os.path.join(rd, j))
            if not win:
                continue
            a, b = win
            seg = weighted(ev, a, b)
            tot = sum(d for d, _ in seg)
            if not tot:
                print("  %-34s no trace coverage" % j); continue
            mean = sum(d * f for d, f in seg) / tot
            acc, p50 = 0.0, None
            for d, f in sorted(seg, key=lambda x: x[1]):
                acc += d
                if p50 is None and acc >= tot / 2:
                    p50 = f
            hist = {}
            for d, f in seg:
                hist[f] = hist.get(f, 0.0) + d
            top = ", ".join("%.0f:%.0f%%" % (f, d / tot * 100) for f, d in sorted(hist.items(), key=lambda x: -x[1])[:4])
            changes = sum(1 for t, _ in ev if a <= t <= b)
            print("  %-34s %-6s cover %5.1f s of %5.1f  changes %4d  mean %4.0f MHz  p50 %4.0f  top %s"
                  % (j, s.get("frameGenPipeline") or "-", tot, b - a, changes, mean, p50, top))


if __name__ == "__main__":
    main()
