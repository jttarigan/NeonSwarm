#!/usr/bin/env python3
"""§5.3 render-cost sweep: Table 4c rows, per-device break-even and Fig. 4 from measured run dirs.

Usage: tools/s53_table.py <run dir> [<run dir> ...] [--csv rows.csv] [--fig fig4.pdf]
Std-lib only, except --fig (matplotlib). Every number comes from the job's frames.csv / summary.json measure phase,
with the definitions of the study text (s5, not released) §5.3:
  gpu      p50 of frames.csv gpu_ms over RENDERED frames (native: the frame; FG: scene + FG passes + generated
           present, the draw that carries the render cost) — the "GPU p50" of Table 4c.
  gpu/pair p50 of the GPU time per rendered frame including the draws until the next one (tools/summarize.py
           gpu/rf); the column to compare SERIAL / ASYNC / ASYNC2, which put the passes in different draws.
  npu      p50 of fg_ms (frame-generator compute per generated frame); '-' for native and re-present controls.
  late %   share of measure-phase intervals > 1.5 periods: iOS presented_interval_ms (true drops), Android
           long_frame (the frame-loop interval).
  int      mean frame interval ms (wall / frames); 16.7 = 60 Hz held.
  speed    simSeconds / wallSeconds; lockstep slows the game instead of dropping work.
  on time  late <= 1 % AND speed >= 0.99. Late % alone misses a uniform slowdown whose intervals stay under
           1.5 periods (Fold 8 k512 native: 20.6 ms intervals, 0 % late, speed 0.81).
  clock    GPU clock p50 MHz from the run's gpufreq.txt (tools/gpufreq_by_job.py), Android only.
  state    stateStart battery state / panel refresh Hz.
Mode: N60 = native at the display rate; N30 = native at half rate + re-present (modeSchedule 0:N30);
FG-<pipeline> = 30 -> 60 frame generation; CTRL = an FG job that generated nothing (no NPU backend): a
re-present control, never an FG row. k = config lightLoop (E3 = 0). PRIMER jobs are skipped.
The break-even of a device (per power state) is the smallest k where N60 is late in every launch while an FG mode is on
time in every launch (frozen joint rule, R2/H4; AS07 2026-11-28)."""
import argparse, csv, json, os, re, statistics, sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import need_data  # noqa: E402

DEVICES = {'Xiaomi 2311DRK48G': 'Poco X6 Pro', 'samsung SM-F971B': 'Galaxy Z Fold 8', 'Apple A14 GPU': 'iPhone 12',
           'Apple A19 Pro GPU': 'iPhone 17 Pro Max', 'iPhone18,2': 'iPhone 17 Pro Max', 'iPhone13,2': 'iPhone 12'}


def pct(v, p):
    if not v: return None
    v = sorted(v); k = (len(v) - 1) * p / 100; lo = int(k); hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def num(s):
    try:
        return float(s) if s not in ('', None) else None
    except ValueError:
        return None


def device_name(dev):
    for key in ('modelIdentifier', 'metalDevice'):
        if dev.get(key) in DEVICES: return DEVICES[dev[key]]
    return dev.get('modelIdentifier') or dev.get('metalDevice') or 'unknown'


def clocks(run_dir):
    """{job dir name: GPU clock p50 MHz} from gpufreq.txt, {} when the run has no trace."""
    p = os.path.join(run_dir, 'gpufreq.txt')
    if not os.path.exists(p): return {}
    out = {}
    for line in open(p):
        m = re.match(r'\s+(\S+)\s.*\sp50\s+(\d+)', line)
        if m: out[m.group(1)] = int(m.group(2))
    return out


def job_row(run_dir, job, clock):
    d = os.path.join(run_dir, job)
    summ = json.load(open(os.path.join(d, 'summary.json')))
    cfg = json.load(open(os.path.join(d, 'config.json')))
    rows = [r for r in csv.DictReader(open(os.path.join(d, 'frames.csv'))) if r['phase'] == 'measure']
    m = summ['measure']
    render, present = int(summ['renderRateHz']), int(summ['presentRateHz'])
    if present != 60: return None                       # §5.3 is the 60 Hz panel target only
    sched = Counter(r.get('mode') for r in rows).most_common(1)[0][0] if cfg.get('modeSchedule') else None
    if sched in ('N30', 'N60'):
        mode = sched
    elif summ.get('frameGenMode') in (None, 'NONE'):
        mode = 'N60' if render == present else 'N30'
    else:
        mode = f"FG-{summ.get('frameGenPipeline') or 'SERIAL'}" if m.get('generatedFrames') else 'CTRL'
    gpu_r = [num(r['gpu_ms']) for r in rows if r['rendered'] == '1' and num(r['gpu_ms']) is not None]
    pairs, acc = [], None
    for r in rows:
        if r['rendered'] == '1':
            if acc is not None: pairs.append(acc)
            acc = 0.0
        if acc is not None: acc = acc + num(r['gpu_ms']) if num(r['gpu_ms']) is not None else None
    pairs = [p for p in pairs if p is not None]
    npu = [num(r['fg_ms']) for r in rows if num(r['fg_ms']) is not None]
    pres = [num(r['presented_interval_ms']) for r in rows if num(r['presented_interval_ms']) is not None]
    period = 1000.0 / present
    late = (sum(x > 1.5 * period for x in pres) / len(pres) if pres
            else sum(r['long_frame'] == '1' for r in rows) / len(rows))
    speed = m['simSeconds'] / m['wallSeconds']
    st = summ.get('stateStart') or {}
    return {'device': device_name(summ.get('device') or {}), 'run': os.path.basename(run_dir.rstrip('/')), 'job': job,
            'k': int(cfg.get('lightLoop') or 0), 'mode': mode, 'gpu': pct(gpu_r, 50), 'gpuPair': pct(pairs, 50),
            'npu': pct(npu, 50), 'latePct': 100 * late, 'intervalMs': 1000 * m['wallSeconds'] / m['frames'],
            'speed': speed, 'onTime': late <= 0.01 and speed >= 0.99, 'clockMHz': clock.get(job),
            'state': f"{st.get('batteryState', '?')}/{st.get('refreshHz', '?')}Hz",
            'thermal': f"{m.get('thermalStateStart')}->{m.get('thermalStateEnd')}",
            'build': ((summ.get('build') or {}).get('gitSha') or '')[:7]}


def collect(run_dirs):
    out = []
    for run in run_dirs:
        clock = clocks(run)
        for job in sorted(os.listdir(run)):
            if 'PRIMER' in job or not os.path.exists(os.path.join(run, job, 'frames.csv')): continue
            r = job_row(run, job, clock)
            if r: out.append(r)
    return out


def power(state):
    return 'plugged' if state.startswith(('charging', 'full')) else 'battery'


def break_even(rows):
    """{(device, power state): (k or None, note)} under the frozen joint rule (R2/H4, AS07 2026-11-28): k is a
    break-even cell when native (N60) is NOT on time in every launch at k AND an FG mode IS on time in every launch at
    k. Every k is checked (before 2026-11-28 the search stopped at the first k where any native launch failed and
    accepted any passing FG launch). The note also names the native edge (last k on time in every launch / first k
    late in every launch) and FG modes on time in only some launches."""
    out = {}
    for key in sorted({(r['device'], power(r['state'])) for r in rows}):
        sel = [r for r in rows if (r['device'], power(r['state'])) == key]
        ks = sorted({r['k'] for r in sel})
        found, last_ok, first_fail, partial = None, None, None, []
        for k in ks:
            native = [r for r in sel if r['k'] == k and r['mode'] == 'N60']
            by_mode = {}
            for r in sel:
                if r['k'] == k and r['mode'].startswith('FG-'): by_mode.setdefault(r['mode'], []).append(r)
            if native and all(r['onTime'] for r in native) and first_fail is None: last_ok = k
            native_fail = bool(native) and not any(r['onTime'] for r in native)
            if native_fail and first_fail is None: first_fail = k
            ok = sorted(m for m, rs in by_mode.items() if all(r['onTime'] for r in rs))
            some = sorted(f"{m} {sum(r['onTime'] for r in rs)}/{len(rs)}" for m, rs in by_mode.items()
                          if any(r['onTime'] for r in rs) and not all(r['onTime'] for r in rs))
            if native_fail and some: partial.append(f'k{k}: ' + ', '.join(some))
            if native_fail and ok and found is None: found = (k, ok)
        if not any(r['mode'] == 'N60' for r in sel): note = 'no native row in this power state'
        elif first_fail is None: note = 'native on time at every k measured'
        else: note = f'native edge between k{last_ok} and k{first_fail}' if last_ok is not None else f'native late from k{first_fail}'
        if found: note += f"; FG on time in every launch at k{found[0]}: " + ', '.join(found[1])
        elif first_fail is not None: note += '; no FG mode on time in every launch where native fails'
        if partial: note += '; on time in some launches only: ' + '; '.join(partial)
        out[key] = (found[0] if found else None, note)
    return out


def f(v, nd=1):
    return '-' if v is None else f'{v:.{nd}f}'


def figure(rows, path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    devs = [d for d in ('Poco X6 Pro', 'iPhone 12', 'iPhone 17 Pro Max', 'Galaxy Z Fold 8')
            if any(r['device'] == d for r in rows)]
    styles = {'N60': ('#1f77b4', 'o', '-'), 'FG-SERIAL': ('#d62728', 's', '-'), 'FG-ASYNC': ('#ff7f0e', '^', '--'),
              'FG-ASYNC2': ('#2ca02c', 'D', '--'), 'N30': ('#7f7f7f', 'v', ':')}
    fig, axes = plt.subplots(1, len(devs), figsize=(3.0 * len(devs), 2.8), sharey=True, squeeze=False)
    for ax, dev in zip(axes[0], devs):
        for (mode, pw), (c, mk, ls) in [((m, p), styles[m]) for m in styles for p in ('battery', 'plugged')]:
            pts = sorted((r['k'], r['intervalMs'], r['onTime']) for r in rows
                         if r['device'] == dev and r['mode'] == mode and power(r['state']) == pw)
            if not pts: continue
            xs = [max(k, 32) for k, _, _ in pts]                 # E3 (k = 0) drawn at the left edge of the log axis
            ax.plot(xs, [y for _, y, _ in pts], color=c, ls=ls, lw=1.2, alpha=1 if pw == 'battery' else 0.55,
                    label=f'{mode}' + (' (plugged)' if pw == 'plugged' else ''))
            for x, (_, y, ok) in zip(xs, pts):
                ax.plot(x, y, marker=mk, ms=4.5, color=c, mfc=c if ok else 'white', alpha=1 if pw == 'battery' else 0.55)
        ax.axhline(1000 / 60, color='k', lw=0.8, ls=':')
        ax.set_xscale('log', base=2)
        ax.set_xticks([32, 64, 128, 256, 512]); ax.set_xticklabels(['E3', '64', '128', '256', '512'])
        ax.set_title(dev, fontsize=9); ax.set_xlabel('light loop k (720p)', fontsize=8)
        ax.tick_params(labelsize=7); ax.grid(alpha=0.25)
        ax.legend(fontsize=6, loc='upper left', frameon=False)
    axes[0][0].set_ylabel('mean frame interval (ms)', fontsize=8)
    fig.text(0.5, -0.02, 'filled marker = on time (late ≤ 1 % and sim speed ≥ 0.99); dotted line = 16.7 ms (60 Hz)',
             ha='center', fontsize=7)
    fig.tight_layout()
    fig.savefig(path, bbox_inches='tight')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('runs', nargs='+'); ap.add_argument('--csv'); ap.add_argument('--fig')
    a = ap.parse_args()
    need_data.need_frames(a.runs)
    rows = collect(a.runs)
    if not rows: need_data.stop('no 60 Hz job in ' + ', '.join(a.runs))
    rows.sort(key=lambda r: (r['device'], power(r['state']), r['k'], r['mode'], r['run']))
    print('| device | k | mode | GPU p50 ms | GPU/pair ms | NPU p50 ms | late % | interval ms | speed | on time | clock MHz | state | run |')
    print('|---|---|---|---|---|---|---|---|---|---|---|---|---|')
    for r in rows:
        print(f"| {r['device']} | {r['k']} | {r['mode']} | {f(r['gpu'])} | {f(r['gpuPair'])} | {f(r['npu'])} | "
              f"{f(r['latePct'])} | {f(r['intervalMs'], 2)} | {f(r['speed'], 2)} | {'yes' if r['onTime'] else 'no'} | "
              f"{r['clockMHz'] or '-'} | {r['state']} | {r['run']} |")
    print()
    for (dev, pw), (k, note) in break_even(rows).items():
        print(f"break-even {dev} ({pw}): {'k' + str(k) if k is not None else 'none'} ({note})")
    if a.csv:
        with open(a.csv, 'w', newline='') as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    if a.fig:
        figure(rows, a.fig)


if __name__ == '__main__':
    sys.exit(main())
