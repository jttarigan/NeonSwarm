#!/usr/bin/env python3
"""KS R4 (2026-11-25): display-level evenness per job from SurfaceFlinger's FrameTimeline display frames.

The POCO's panel runs at 120 Hz while the game presents at 60 Hz, so display intervals fall on 8.33-ms vsync steps:
2 steps (16.7 ms) = even, a 1 + 3 step pair (8.3 + 25 ms) = two presents latched one vsync apart (judder at
unchanged mean rate), >= 4 steps (>= 33 ms) = a missed 60 Hz period. Intervals are kept in time order: 1-step and
3-step shares are printed separately, and "in adjacent 8.3+25 pairs" tests the pairing (AS05, 2026-11-28). These are
SurfaceFlinger display frames, not our layer's frames (labelled as such in the paper). Our Vulkan surface gets no per-layer surface
frames, so display frames (layer NULL) stand in; the game is the only full-screen layer that changes.
Usage: tools/display_evenness.py <trace.pftrace> <run dir> [...]   (TRACE_PROCESSOR as in gpufreq_by_job)
"""
import collections, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import frametimeline_by_job as f  # noqa: E402
from gpufreq_by_job import measure_window  # noqa: E402

STEP = 1000.0 / 120


def evenness(ts_s):
    """Counts over display intervals IN TIME ORDER (AS05, DA-20261126-1, 2026-11-28; before, the intervals were sorted
    and the 1- and 3-step counts summed, so the 8.3 + 25 ms pairing was assumed, not tested)."""
    ints = [(y - x) * 1000 for x, y in zip(ts_s, ts_s[1:])]
    if not ints: return None
    steps = [round(i / STEP) for i in ints]; n = len(steps)
    c = collections.Counter(steps)
    paired = [False] * n   # interval i belongs to an adjacent (1, 3) or (3, 1) pair
    for i in range(n - 1):
        if {steps[i], steps[i + 1]} == {1, 3}: paired[i] = paired[i + 1] = True
    return {'n': n, 'even2': c.get(2, 0) / n, 'step1': c.get(1, 0) / n, 'step3': c.get(3, 0) / n,
            'ge4': sum(v for k, v in c.items() if k >= 4) / n, 'le0': sum(v for k, v in c.items() if k <= 0) / n,
            'alternating': sum(paired) / n,
            'p50': sorted(ints)[n // 2]}


def main():
    if len(sys.argv) < 3:
        print(__doc__.strip()); sys.exit(2)
    ev = [e[0] for e in f.frames(sys.argv[1], f.QUERY_DISPLAY)]
    print("job | coverage % | intervals | 2-step (16.7 ms) % | 1-step (8.3 ms) % | 3-step (25 ms) % | in adjacent 8.3+25 pairs % (each interval once) | >= 4 steps (>= 33 ms) % | p50 ms")
    for rd in sys.argv[2:]:
        for j in sorted(d for d in os.listdir(rd) if d[:2].isdigit() and "PRIMER" not in d):
            win, s = measure_window(os.path.join(rd, j))
            if not win: continue
            a, b = win[0] + 1.0, win[1] - 1.0
            sel = [t for t in ev if a <= t <= b]
            # CC-20261128-1 M4 / CC-20261130-1 B2: coverage = display frames / frames the app submitted in the window
            # (not / presentRateHz x seconds, which marked every job below real time UNUSABLE); usable only at >= 95 %
            n_sub = f.submitted_in_window(os.path.join(rd, j), s, a, b)
            cov = 100.0 * len(sel) / n_sub if n_sub else 0.0
            r = evenness(sel)
            if not r: continue
            le0 = " (<= 0-step %.2f %%)" % (100 * r['le0']) if r['le0'] else ""
            print(f"{os.path.basename(rd)}/{j} | {cov:.0f}{'' if cov >= 95 else ' UNUSABLE'} | {r['n']} | {100 * r['even2']:.1f} | {100 * r['step1']:.1f} | {100 * r['step3']:.1f} | "
                  f"{100 * r['alternating']:.1f} | {100 * r['ge4']:.2f} | {r['p50']:.2f}{le0}")


if __name__ == "__main__":
    main()
