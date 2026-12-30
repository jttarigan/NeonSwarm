#!/usr/bin/env python3
"""F03 (RE-20261201-1, revision plan of 2026-12-01): GPU clock state vs temperature on the POCO X6 Pro, per job.

Serves F03 (its clock and temperature columns also feed tools/table4_boundary.py, the "new Table 4" of
revision plan of 2026-12-01, row "S4 + F03"). Std-lib only, plus
the local Perfetto trace_processor that tools/gpufreq_by_job.py already uses (read-only, seconds).

Population: every archived POCO X6 Pro job (summary.json device.modelIdentifier 'Xiaomi 2311DRK48G') under the results
root whose test id has "E4" and whose light loop k >= 64. Scheduled sessions (lightLoopSchedule, k stepping every
60 s) enter with their k >= 64 frames only. With --context also the 2026-10-05 SERIAL launch at the 265 MHz floor.

Per job (measure phase only):
  clock   share of measure time at 740, 601 and 265 MHz, the ceiling (highest step held >= 1 % of the time), number of
          clock events in the window, from the Perfetto gpufreq trace of the run (results/android/perfetto/
          gpufreq_<run>.pftrace, or the latest earlier trace whose span covers the job; the same weighting as
          tools/gpufreq_by_job.py). Runs with no trace: "no trace".
  floor?  a job with <= 3 clock events in the window and >= 5 % at 265 MHz is checked for a trace artefact: GPU ms p50
          of the rendered frames inside the 265 MHz part vs outside it (a real 265 MHz phase would be ~2.8x slower than
          740). 740 % "excl. floor" = 740 share of the non-265 time when the ratio is 0.8-1.25 (artefact), else = raw.
  temps   battery (frames.csv battery_temp_c, BatteryManager) at the first measure frame and max; host_thermal.csv
          (dumpsys thermalservice, every ~2 s) BATTERY and SKIN first sample in the window and max; max thermal status
          of all host_thermal sensors and of frames.csv thermal_state.
Launch level: a launch "fell mid-launch" when it holds >= 30 s at 740 MHz and, after its last 740 MHz moment, >= 30 s of
measured time whose ceiling is <= 601 MHz. Reported: time of the last 740 MHz moment and the battery / skin temperature
there (host_thermal nearest sample at or before).

Usage: tools/clock_vs_temp.py [--root results/android/NeonSwarmResults] [--perfetto results/android/perfetto]
                              [--csv out.csv] [--md out.md] [--context]
"""
import argparse, bisect, csv, datetime as dt, json, os, re, statistics, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gpufreq_by_job import gpufreq_events, weighted  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POCO = 'Xiaomi 2311DRK48G'
RESET = '2026-11-11'
# pre-reset 2026-10-05 FG launches (E0/E3 720p, SERIAL + ASYNC; Table 3's x3 = the first three, no clock trace) and the
# one traced launch with SERIAL at the 265 MHz floor (F03 "what temperature does not explain")
CONTEXT_RUNS = ['2026-10-05T06-52-07Z', '2026-10-05T06-57-02Z', '2026-10-05T07-01-59Z', '2026-10-05T12-52-33Z',
                '2026-10-05T13-02-49Z']


def epoch(s):
    return dt.datetime.strptime(s, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc).timestamp()


def num(s):
    try:
        return float(s) if s not in ('', None) else None
    except ValueError:
        return None


def hhmm(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime('%H:%M:%SZ')


class Traces:
    """Perfetto gpufreq traces by run id; events cached."""
    def __init__(self, d):
        self.d = d
        self.files = sorted(f for f in os.listdir(d) if f.startswith('gpufreq_') and f.endswith('.pftrace')) if os.path.isdir(d) else []
        self.cache = {}

    def events(self, name):
        if name not in self.cache:
            self.cache[name] = gpufreq_events(os.path.join(self.d, name))
        return self.cache[name]

    def for_window(self, run, a, b):
        """(trace file, events) covering [a, b]: the run's own trace, else the latest earlier one that spans it."""
        own = f'gpufreq_{run}.pftrace'
        cands = ([own] if own in self.files else []) + [f for f in reversed(self.files) if f < own and f != own]
        for f in cands[:4]:
            ev = self.events(f)
            if ev and ev[0][0] <= a + 1 and ev[-1][0] >= b - 30:   # last event may precede the end of a steady job
                return f, ev
        return None, None


def sitting(run, state):
    d = run[:10]
    lab = 'N03 2026-12-01' if d == '2026-12-01' else d
    lab += ' pre-reset' if d < RESET else ' post-reset'
    return f"{lab}, {'charger' if state in ('charging', 'full') else 'battery'}"


def mode_of(job, s):
    if '-n30' in job: return 'N30'
    if s.get('frameGenMode') in (None, 'NONE', 'OFF'):
        return 'N60' if int(s.get('renderRateHz') or 60) == int(s.get('presentRateHz') or 60) else 'N30'
    return 'FG-' + (s.get('frameGenPipeline') or 'SERIAL')


def host_rows(run_dir):
    p = os.path.join(run_dir, 'host_thermal.csv')
    out = []
    if not os.path.exists(p): return out
    for r in csv.DictReader(open(p)):
        try: out.append((epoch(r['utc_time']), r['sensor'], float(r['temp_c']), int(float(r['status'] or 0))))
        except (ValueError, KeyError): pass
    return out


def host_at(rows, sensor, t):
    """Value of `sensor` at the last sample at or before t (else the first after)."""
    v = [(ts, x) for ts, s, x, _ in rows if s == sensor]
    if not v: return None
    i = bisect.bisect_right([ts for ts, _ in v], t) - 1
    return v[max(i, 0)][1]


def windows(t0, rows):
    """Contiguous runs of the selected frames -> [(start epoch, end epoch)]."""
    out, prev = [], None
    for r in rows:
        f = int(r['frame']); w = t0 + float(r['wall_s'])
        if prev is not None and f == prev + 1: out[-1][1] = w
        else: out.append([w, w])
        prev = f
    return [(a, b) for a, b in out if b > a]


def clock_at(ev_t, ev_f, t):
    i = bisect.bisect_right(ev_t, t) - 1
    return ev_f[i] if i >= 0 else None


def job_record(run_dir, job, traces, context=False):
    d = os.path.join(run_dir, job)
    s = json.load(open(os.path.join(d, 'summary.json')))
    cfg = json.load(open(os.path.join(d, 'config.json'))) if os.path.exists(os.path.join(d, 'config.json')) else {}
    run = os.path.basename(run_dir.rstrip('/'))
    sched = bool(cfg.get('lightLoopSchedule'))
    rows = [r for r in csv.DictReader(open(os.path.join(d, 'frames.csv'), newline='')) if r['phase'] == 'measure']
    if sched: rows = [r for r in rows if int(r.get('light_loop') or 0) >= 64]
    if not rows: return None
    t0 = epoch(s['startedAt'])
    wins = windows(t0, rows)
    a, b = wins[0][0], wins[-1][1]
    st = s.get('stateStart') or {}
    rec = {'run': run, 'job': job, 'sitting': sitting(run, str(st.get('batteryState'))), 'context': context,
           'k': 'sched 64-256' if sched else int(cfg.get('lightLoop') or 0), 'mode': mode_of(job, s),
           'power': st.get('batteryState'), 'brightness': st.get('brightness'), 'brightnessAuto': st.get('brightnessAuto'),
           'build': ((s.get('build') or {}).get('gitSha') or '')[:7], 'start': hhmm(a), 'end': hhmm(b),
           'startEpoch': a, 'endEpoch': b, 'measuredS': sum(y - x for x, y in wins)}
    # clock
    tf, ev = traces.for_window(run, a, b)
    rec['trace'] = tf or 'no trace'
    seg, hist, events = [], {}, None
    if ev:
        for x, y in wins: seg += weighted(ev, x, y)
        tot = sum(t for t, _ in seg)
        for t, f in seg: hist[f] = hist.get(f, 0.0) + t
        events = sum(1 for t, _ in ev if any(x <= t <= y for x, y in wins))
        if tot:
            sh = {f: t / tot for f, t in hist.items()}
            rec.update({'cover': tot, 'events': events, 'p740': 100 * sh.get(740.0, 0), 'p601': 100 * sh.get(601.0, 0),
                        'p265': 100 * sh.get(265.0, 0),
                        'ceiling': max(f for f, x in sh.items() if x >= 0.01),
                        'top': ', '.join(f'{f:.0f}:{100 * x:.0f}%' for f, x in sorted(sh.items(), key=lambda kv: -kv[1])[:3])})
            # floor-artefact check
            rec['floorRatio'] = None
            rec['p740x'] = rec['p740']
            if events <= 3 and rec['p265'] >= 5:
                ev_t = [t for t, _ in ev]; ev_f = [f for _, f in ev]
                lo, hi = [], []
                for r in rows:
                    g = num(r['gpu_ms'])
                    if r['rendered'] != '1' or g is None: continue
                    (lo if clock_at(ev_t, ev_f, t0 + float(r['wall_s'])) == 265.0 else hi).append(g)
                if lo and hi:
                    ratio = statistics.median(lo) / statistics.median(hi)
                    rec['floorRatio'] = ratio
                    if 0.8 <= ratio <= 1.25 and rec['p265'] < 100:
                        rec['p740x'] = 100 * sh.get(740.0, 0) / (1 - sh.get(265.0, 0))
    # temperatures
    bt = [num(r['battery_temp_c']) for r in rows if num(r['battery_temp_c']) is not None]
    rec['battStart'] = bt[0] if bt else None
    rec['battMax'] = max(bt) if bt else None
    ts = [int(float(r['thermal_state'])) for r in rows if num(r.get('thermal_state')) is not None]
    rec['thermalFrames'] = max(ts) if ts else None
    hr = [x for x in host_rows(run_dir) if a - 3 <= x[0] <= b + 1]
    for sensor, key in (('BATTERY', 'hBatt'), ('SKIN', 'skin')):
        v = [x for t, sn, x, _ in hr if sn == sensor]
        rec[key + 'Start'] = v[0] if v else None
        rec[key + 'Max'] = max(v) if v else None
    rec['thermalHost'] = max((stt for *_, stt in hr), default=None)
    rec['late'] = sum(r.get('long_frame') == '1' for r in rows); rec['n'] = len(rows)
    # clock while any host sensor reported a status > 0 (sample held for 2 s, the host_thermal period)
    if ev and rec['thermalHost']:
        hot = sorted({t for t, _, _, stt in hr if stt > 0})
        hs = {}
        for t in hot:
            for x, y in wins:
                for d_, f in weighted(ev, max(x, t), min(y, t + 2.0)) if min(y, t + 2.0) > max(x, t) else []:
                    hs[f] = hs.get(f, 0.0) + d_
        tot = sum(hs.values())
        rec['hotSensors'] = ', '.join(sorted({f'{sn}:{stt}' for _, sn, _, stt in hr if stt > 0}))
        rec['hotFirst'] = hhmm(hot[0]) if hot else None
        rec['hotClock'] = (f'{tot:.0f} s: ' + ', '.join(f'{f:.0f}:{100 * x / tot:.0f}%' for f, x in
                           sorted(hs.items(), key=lambda kv: -kv[1])[:3])) if tot else None
    rec['_ev'] = ev
    return rec


def launch_fall(recs, host):
    """(fell?, last 740 epoch, battery and skin there, seconds at <= 601 ceiling after it)."""
    ev = next((r['_ev'] for r in recs if r.get('_ev')), None)
    if not ev: return None
    wins = []
    for r in recs: wins.append((r['startEpoch'], r['endEpoch']))
    at740, last740 = 0.0, None
    # walk segments in time order, remembering their absolute positions
    segs = []
    for x, y in sorted(wins):
        prev_t = prev_f = None
        for t, f in ev + [(y + 1, None)]:
            if prev_t is not None:
                lo, hi = max(x, prev_t), min(y, t)
                if hi > lo: segs.append((lo, hi, prev_f))
            prev_t, prev_f = t, f
            if t > y: break
    for lo, hi, f in segs:
        if f == 740.0: at740 += hi - lo; last740 = hi
    if not last740 or at740 < 30: return {'fell': False, 'at740': at740}
    after = [(lo, hi, f) for lo, hi, f in segs if lo >= last740 - 1e-6]
    after_s = sum(hi - lo for lo, hi, _ in after)
    hist = {}
    for lo, hi, f in after: hist[f] = hist.get(f, 0) + hi - lo
    ceil_after = max((f for f, t in hist.items() if after_s and t / after_s >= 0.01), default=None)
    fell = after_s >= 30 and ceil_after is not None and ceil_after <= 601
    return {'fell': fell, 'at740': at740, 'last740': last740, 'afterS': after_s, 'ceilAfter': ceil_after,
            'batt': host_at(host, 'BATTERY', last740), 'skin': host_at(host, 'SKIN', last740)}


def collect(root, traces, context=False):
    recs = []
    for run in sorted(os.listdir(root)):
        rd = os.path.join(root, run)
        if not os.path.isdir(rd): continue
        for job in sorted(os.listdir(rd)):
            p = os.path.join(rd, job, 'summary.json')
            if 'PRIMER' in job or not os.path.exists(p) or not os.path.exists(os.path.join(rd, job, 'frames.csv')): continue
            s = json.load(open(p))
            if (s.get('device') or {}).get('modelIdentifier') != POCO: continue
            cfg = json.load(open(os.path.join(rd, job, 'config.json'))) if os.path.exists(os.path.join(rd, job, 'config.json')) else {}
            if context and run in CONTEXT_RUNS:
                r = job_record(rd, job, traces, context=True)
                if r: recs.append(r)
                continue
            if 'E4' not in job: continue
            sched = cfg.get('lightLoopSchedule') or ''
            if int(cfg.get('lightLoop') or 0) < 64 and not any(int(x.split(':')[1]) >= 64 for x in sched.split(',') if ':' in x):
                continue
            r = job_record(rd, job, traces)
            if r: recs.append(r)
    return recs


def f1(v, nd=1):
    return '–' if v is None else f'{v:.{nd}f}'


def rng(v):
    v = [x for x in v if x is not None]
    if not v: return '–'
    return f'{min(v):.1f}' if min(v) == max(v) else f'{min(v):.1f}–{max(v):.1f}'


def summarise(recs, root):
    main = [r for r in recs if not r['context'] and 'p740' in r]
    lines = []
    def group_lines(sel, label):
        g = {'740 >= 90 % of the job': [r for r in sel if r['p740x'] >= 90],
             '740 > 0 and < 90 % (partial)': [r for r in sel if 1 <= r['p740x'] < 90],
             'no 740 (< 1 %)': [r for r in sel if r['p740x'] < 1]}
        lines.append(f'\n**{label}** ({len(sel)} jobs with a trace, {len({r["run"] for r in sel})} launches)\n')
        lines.append('| group | jobs | launches | battery at start °C | battery max °C | host BATTERY max °C | SKIN max °C | ceilings | thermal status (frames / host) |')
        lines.append('|---|---|---|---|---|---|---|---|---|')
        for name, rs in g.items():
            if not rs: lines.append(f'| {name} | 0 | 0 | – | – | – | – | – | – |'); continue
            ceil = ', '.join(f'{c:.0f}×{n}' for c, n in sorted({r['ceiling']: sum(1 for x in rs if x['ceiling'] == r['ceiling']) for r in rs}.items()))
            lines.append(f"| {name} | {len(rs)} | {len({r['run'] for r in rs})} | {rng([r['battStart'] for r in rs])} | "
                         f"{rng([r['battMax'] for r in rs])} | {rng([r['hBattMax'] for r in rs])} | {rng([r['skinMax'] for r in rs])} | {ceil} | "
                         f"{rng([r['thermalFrames'] for r in rs]).replace('.0', '')} / {rng([r['thermalHost'] for r in rs]).replace('.0', '')} |")
        return g
    to1129 = [r for r in main if r['run'] < '2026-12-01']
    g_all = group_lines(to1129, 'POCO, E4, k >= 64, launches 2026-10-17 … 2026-11-29 (the plan\'s population)')
    nat = [r for r in to1129 if r['mode'] in ('N60', 'FG-ASYNC', 'FG-ASYNC2')]
    group_lines(nat, 'Same, native N60 + ASYNC + ASYNC2 only (the GPU-bound jobs; SERIAL and N30 idle the GPU between pairs and pick lower steps at any temperature)')
    n03 = [r for r in main if r['run'] >= '2026-12-01']
    if n03: group_lines(n03, 'N03 2026-12-01 (today, x6p, k = 192 native + ASYNC2, 6 launches)')
    return lines, g_all


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--root', default=os.path.join(ROOT, 'results/android/NeonSwarmResults'))
    ap.add_argument('--perfetto', default=os.path.join(ROOT, 'results/android/perfetto'))
    ap.add_argument('--csv'); ap.add_argument('--md'); ap.add_argument('--context', action='store_true')
    a = ap.parse_args()
    traces = Traces(a.perfetto)
    recs = collect(a.root, traces, a.context)
    keys = ['sitting', 'run', 'job', 'k', 'mode', 'power', 'brightness', 'brightnessAuto', 'build', 'start', 'end',
            'measuredS', 'trace', 'cover', 'events', 'p740', 'p601', 'p265', 'p740x', 'floorRatio', 'ceiling', 'top',
            'battStart', 'battMax', 'hBattStart', 'hBattMax', 'skinStart', 'skinMax', 'thermalFrames', 'thermalHost',
            'hotSensors', 'hotFirst', 'hotClock', 'late', 'n', 'context']
    if a.csv:
        with open(a.csv, 'w', newline='') as fh:
            w = csv.DictWriter(fh, fieldnames=keys, extrasaction='ignore'); w.writeheader()
            for r in recs:
                w.writerow({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items() if k in keys})
    out = []
    out.append('| sitting | run | job | k | mode | 740 % | 601 % | 265 % | 740 % excl. floor artefact | ceiling MHz | events | late / n | battery start / max °C | host BATTERY start / max | SKIN start / max | thermal status frames / host |')
    out.append('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
    for r in recs:
        if 'p740' not in r:
            out.append(f"| {r['sitting']}{' [context]' if r['context'] else ''} | {r['run']} | {r['job']} | {r['k']} | {r['mode']} | no trace | | | | | | {r['late']} / {r['n']} | "
                       f"{f1(r['battStart'])} / {f1(r['battMax'])} | {f1(r['hBattStart'])} / {f1(r['hBattMax'])} | {f1(r['skinStart'])} / {f1(r['skinMax'])} | {r['thermalFrames']} / {r['thermalHost']} |")
            continue
        fx = f" (ratio {r['floorRatio']:.2f})" if r.get('floorRatio') is not None else ''
        out.append(f"| {r['sitting']}{' [context]' if r['context'] else ''} | {r['run']} | {r['job']} | {r['k']} | {r['mode']} | {f1(r['p740'], 0)} | {f1(r['p601'], 0)} | "
                   f"{f1(r['p265'], 0)} | {f1(r['p740x'], 0)}{fx} | {r['ceiling']:.0f} | {r['events']} | {r['late']} / {r['n']} | {f1(r['battStart'])} / {f1(r['battMax'])} | "
                   f"{f1(r['hBattStart'])} / {f1(r['hBattMax'])} | {f1(r['skinStart'])} / {f1(r['skinMax'])} | {r['thermalFrames']} / {r['thermalHost']} |")
    summ, _ = summarise(recs, a.root)
    falls = []
    for run in sorted({r['run'] for r in recs if not r['context']}):
        rs = sorted([r for r in recs if r['run'] == run and 'p740' in r], key=lambda r: r['startEpoch'])
        if not rs: continue
        f = launch_fall(rs, host_rows(os.path.join(a.root, run)))
        if f is None: continue
        falls.append((run, f))
    fl = ['\n**Launch level: did the clock fall from 740 to a <= 601 MHz ceiling mid-launch?**\n',
          '| run | s at 740 | fell | last 740 MHz moment | host BATTERY there °C | SKIN there °C | s after it | ceiling after |',
          '|---|---|---|---|---|---|---|---|']
    for run, f in falls:
        if not f.get('last740'):
            fl.append(f"| {run} | {f['at740']:.0f} | no (never 740) | – | – | – | – | – |"); continue
        fl.append(f"| {run} | {f['at740']:.0f} | {'**yes**' if f['fell'] else 'no'} | {hhmm(f['last740'])} | {f1(f['batt'])} | {f1(f['skin'])} | "
                  f"{f['afterS']:.0f} | {f1(f['ceilAfter'], 0)} |")
    hot = [r for r in recs if r.get('hotSensors')]
    hl = ['\n**Jobs where a host_thermal sensor reported status > 0** (dumpsys thermalservice per-sensor status; frames.csv '
          'thermal_state is the PowerManager status)\n', '| run | job | sensors:status | first | clock while status > 0 |', '|---|---|---|---|---|']
    hl += [f"| {r['run']} | {r['job']} | {r['hotSensors']} | {r['hotFirst']} | {r.get('hotClock') or '–'} |" for r in hot]
    text = '\n'.join(out + summ + fl + hl)
    print(text)
    if a.md:
        with open(a.md, 'w') as fh: fh.write(text + '\n')


if __name__ == '__main__':
    main()
