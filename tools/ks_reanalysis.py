#!/usr/bin/env python3
"""KS re-analysis of existing logs (KS-20261123-1, DESIGN.md work order 2): no new runs, std-lib only.

Per job of the given run dirs (measure phase only):
  pacing  interval p50/p95/p99/p99.9/max (iOS: presented_interval_ms = display; Android: present_interval_ms =
          draw-callback delta, KS D06 "callback pacing"), late count and % (policy_replay.late: iOS presented > 1.5
          periods, Android long_frame flag), late bursts (runs of consecutive late frames: count, longest, longest in
          ms), sim speed (sim s / wall s), content age added by the pipeline in ms (KS D05).
  npu     fg_ms per generated frame: p50/p95/p99/max and the share above the 2-period pair budget (H1 tails, D02).
  energy  (battery jobs) time-integrated power (sample and hold; AS02 2026-11-28; old distinct-sample mean kept as
          *Unique* columns for sensitivity), all vs after the frozen E1 unit rule
          (tools/energy_rule.py tripped_frames), excluded seconds, mJ/frame with and without (D10, G29).
Usage: tools/ks_reanalysis.py [--csv out.csv] <run dir | job dir> ...
"""
import argparse, csv, json, math, os, statistics, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from energy_rule import tripped_frames  # noqa: E402

AGE_PERIODS = {'SERIAL': 1, 'ASYNC': 2, 'ASYNC2': 3}   # §3.4: +1/+2/+3 present periods vs native (N30: +0.5 mean)


def num(s):
    try:
        v = float(s)
        return None if math.isnan(v) else v
    except (TypeError, ValueError):
        return None


def pct(v, q):
    if not v: return None
    v = sorted(v); i = q / 100 * (len(v) - 1); lo = math.floor(i); hi = math.ceil(i)
    return v[lo] + (v[hi] - v[lo]) * (i - lo)


def job_dirs(paths):
    for p in paths:
        if os.path.isfile(os.path.join(p, 'frames.csv')): yield p; continue
        for d in sorted(os.listdir(p)):
            j = os.path.join(p, d)
            if os.path.isfile(os.path.join(j, 'frames.csv')) and 'PRIMER' not in d: yield j


def analyse(j):
    s = json.load(open(os.path.join(j, 'summary.json')))
    period = 1000.0 / float(s.get('presentRateHz') or 60)
    rows = [r for r in csv.DictReader(open(os.path.join(j, 'frames.csv'), newline='')) if r['phase'] == 'measure']
    if not rows: return None
    ios = any(num(r.get('presented_interval_ms')) is not None for r in rows)
    col = 'presented_interval_ms' if ios else 'present_interval_ms'
    ints = [x for x in (num(r.get(col)) for r in rows) if x]
    late_flags = []   # AS08 (2026-11-28): one signal per platform, its own n; an iOS row without a presented
    for r in rows:    # timestamp is left out (None), no longer judged by the callback flag
        pres = num(r.get('presented_interval_ms'))
        if ios: late_flags.append(pres > 1.5 * period if pres is not None else None)
        else: late_flags.append(r.get('long_frame') == '1')
    n_sig = sum(f is not None for f in late_flags)
    bursts, cur, cur_ms, longest_ms = [], 0, 0.0, 0.0
    for r, f in zip(rows, late_flags):
        if f:
            cur += 1; cur_ms += num(r.get(col)) or 0.0
        elif cur:
            bursts.append(cur); longest_ms = max(longest_ms, cur_ms); cur, cur_ms = 0, 0.0
    if cur: bursts.append(cur); longest_ms = max(longest_ms, cur_ms)
    w0, w1 = num(rows[0]['wall_s']), num(rows[-1]['wall_s'])
    t0, t1 = num(rows[0]['sim_s']), num(rows[-1]['sim_s'])
    speed = (t1 - t0) / (w1 - w0) if w1 and w0 is not None and w1 > w0 else None
    pipe = (s.get('frameGenPipeline') or '').upper() or None
    fg = [x for x in (num(r.get('fg_ms')) for r in rows if r.get('generated') == '1') if x is not None]
    out = {'job': os.path.relpath(j), 'device': (s.get('device') or {}).get('modelIdentifier') if isinstance(s.get('device'), dict) else s.get('device'),
           'test': s.get('testId'), 'pipeline': pipe if s.get('frameGenMode') not in (None, 'NONE', 'OFF') else None,
           'signal': 'display' if ios else 'callback', 'periodMs': round(period, 3), 'n': len(ints),
           'p50': pct(ints, 50), 'p95': pct(ints, 95), 'p99': pct(ints, 99), 'p999': pct(ints, 99.9), 'max': max(ints) if ints else None,
           'late': sum(bool(f) for f in late_flags), 'lateN': n_sig, 'noSignal': len(rows) - n_sig,
           'latePct': 100.0 * sum(bool(f) for f in late_flags) / n_sig if n_sig else None, 'bursts': len(bursts),
           'longestBurst': max(bursts) if bursts else 0, 'longestBurstMs': longest_ms, 'simSpeed': speed,
           'contentAgeAddedMs': AGE_PERIODS.get(pipe, 0) * period if fg else None,
           'npuN': len(fg), 'npuP50': pct(fg, 50), 'npuP95': pct(fg, 95), 'npuP99': pct(fg, 99), 'npuMax': max(fg) if fg else None,
           'npuOverPairPct': 100.0 * sum(x > 2 * period for x in fg) / len(fg) if fg else None}
    try: man = json.load(open(os.path.join(os.path.dirname(os.path.normpath(j)), 'run.json')))
    except Exception: man = {}
    # CC-20261128-1 B5: a launch marked rejected in run.json is flagged on every row and gets no energy
    out['runRejected'] = str(man['rejected'])[:80] if man.get('rejected') else None
    out['energySession'] = bool(man.get('energySession'))
    state = (s.get('stateStart') or {})
    if not ios and str(state.get('batteryState', '')).lower() == 'unplugged' and not out['runRejected']:
        bad, n_units, n_bad = tripped_frames(os.path.join(j, 'frames.csv'))
        # AS02 (DA-20261126-1, 2026-11-28): time integral, sample and hold (the power logged at frame i-1 holds until
        # frame i); the old mean of distinct (current, voltage) readings stays as *Unique* for the sensitivity check.
        seen_all, seen_kept, p_all, p_kept, excl_s, last_w, last_p = set(), set(), [], [], 0.0, None, None
        e_all = t_all = e_kept = t_kept = 0.0
        for r in rows:
            w = num(r['wall_s']); is_bad = int(r['frame']) in bad
            if last_w is not None and w is not None:
                dt = w - last_w
                if is_bad: excl_s += dt
                if last_p is not None and dt > 0:
                    e_all += last_p * dt; t_all += dt
                    if not is_bad: e_kept += last_p * dt; t_kept += dt
            last_w = w
            p = num(r.get('power_w')); k = (r.get('battery_current_ma'), r.get('battery_voltage_mv'))
            last_p = p
            if p is None: continue
            if k not in seen_all: seen_all.add(k); p_all.append(p)
            if not is_bad and k not in seen_kept: seen_kept.add(k); p_kept.append(p)
        mi = statistics.fmean(ints) if ints else None
        # CC B5: kept energy per frame uses the mean interval of the kept frames (equal to mi when nothing tripped)
        ints_k = [x for x in (num(r.get(col)) for r in rows if int(r['frame']) not in bad) if x]
        mik = statistics.fmean(ints_k) if ints_k else None
        pa = e_all / t_all if len(p_all) >= 5 and t_all > 0 else None
        pk = e_kept / t_kept if len(p_kept) >= 5 and t_kept > 0 else None
        pau = statistics.fmean(p_all) if len(p_all) >= 5 else None
        pku = statistics.fmean(p_kept) if len(p_kept) >= 5 else None
        out.update({'powerAllW': pa, 'powerKeptW': pk, 'samplesAll': len(p_all), 'samplesKept': len(p_kept),
                    'unitsTripped': f'{n_bad}/{n_units}', 'excludedS': excl_s, 'energyAllJ': e_all, 'secondsAll': t_all,
                    'mJAll': pa * mi if pa and mi else None, 'mJKept': pk * mik if pk and mik else None,
                    'powerAllWUnique': pau, 'powerKeptWUnique': pku,
                    'mJAllUnique': pau * mi if pau and mi else None, 'mJKeptUnique': pku * mik if pku and mik else None})
    return out


def fmt(v, d=1):
    return '–' if v is None else (f'{v:.{d}f}' if isinstance(v, float) else str(v))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0]); ap.add_argument('paths', nargs='+'); ap.add_argument('--csv')
    a = ap.parse_args()
    res = [r for r in (analyse(j) for j in job_dirs(a.paths)) if r]
    print('| job | sig | n | p50 | p95 | p99 | p99.9 | max | late % | bursts / longest (ms) | speed | +age ms | NPU p50/p99/max | NPU>pair % | P all/kept W | mJ all/kept (old kept) | excl s |')
    print('|' + '---|' * 17)
    for r in res:
        print(f"| {r['job'].split('NeonSwarmResults/')[-1]}{' REJECTED' if r.get('runRejected') else ''} | {r['signal'][0]} | {r['n']} | {fmt(r['p50'],2)} | {fmt(r['p95'],2)} | {fmt(r['p99'],2)} | "
              f"{fmt(r['p999'],2)} | {fmt(r['max'])} | {fmt(r['latePct'],2)} | {r['bursts']} / {r['longestBurst']} ({fmt(r['longestBurstMs'],0)}) | "
              f"{fmt(r['simSpeed'],3)} | {fmt(r['contentAgeAddedMs'])} | {fmt(r['npuP50'])}/{fmt(r['npuP99'])}/{fmt(r['npuMax'])} | "
              f"{fmt(r['npuOverPairPct'],2)} | {fmt(r.get('powerAllW'),2)}/{fmt(r.get('powerKeptW'),2)} | "
              f"{fmt(r.get('mJAll'))}/{fmt(r.get('mJKept'))} ({fmt(r.get('mJKeptUnique'))}) | {fmt(r.get('excludedS'),0) if 'excludedS' in r else '–'} |")
    if a.csv and res:
        keys = sorted({k for r in res for k in r})
        with open(a.csv, 'w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(res)


if __name__ == '__main__':
    main()
