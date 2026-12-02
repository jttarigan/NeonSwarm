#!/usr/bin/env python3
"""New Table 4 (RE-20261201-1, FABLE_LENGTH_20261201.md §3 row "S4 + F03"; serves F03): POCO boundary cells by clock
state. k = 192 and 256 x three sittings (2026-10-25 charger, 2026-11-25 battery, 2026-11-29 battery): native (N60) and
FG-ASYNC2 GPU ms per pair (+ NPU p50), late %, sim speed (tools/s53_table.py definitions, ranges over the repeats), GPU
clock state (tools/clock_vs_temp.py per job), battery temperature (frames.csv battery_temp_c, first measure frame ..
max), mJ per frame (tools/ks_reanalysis.py analyse(): time-integrated, after the frozen burst rule = mJKept; battery
launches only). With --n03 the 2026-12-01 N03 launches (k = 192 only) are added below the six rows as an addendum.
Usage: tools/table4_boundary.py [--n03] [--md out.md]   (std-lib only; reads results/android/NeonSwarmResults)
"""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import s53_table  # noqa: E402
from ks_reanalysis import analyse  # noqa: E402
from clock_vs_temp import Traces, job_record  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, 'results/android/NeonSwarmResults')
SITTINGS = [('2026-10-25 pre-reset, charger', ['2026-10-25T08-00-43Z', '2026-10-25T08-04-03Z', '2026-10-25T08-07-23Z',
                                              '2026-10-25T08-10-55Z']),
            ('2026-11-25 post-reset, battery', ['2026-11-25T07-55-37Z', '2026-11-25T08-18-08Z', '2026-11-25T08-40-09Z']),
            ('2026-11-29 post-reset, battery (P1)', ['2026-11-29T09-48-14Z', '2026-11-29T09-54-56Z', '2026-11-29T10-01-52Z'])]
N03 = ('2026-12-01 N03, battery', ['2026-12-01T06-59-07Z', '2026-12-01T07-02-50Z', '2026-12-01T07-06-31Z',
                                   '2026-12-01T07-10-26Z', '2026-12-01T07-14-08Z', '2026-12-01T07-17-57Z'])


def rng(v, nd=1, unit=''):
    v = [x for x in v if x is not None]
    if not v: return '–'
    a, b = min(v), max(v)
    return (f'{a:.{nd}f}' if round(a, nd) == round(b, nd) else f'{a:.{nd}f}–{b:.{nd}f}') + unit


def clock_state(recs):
    parts = []
    for r in recs:
        if 'p740' not in r: parts.append('no trace'); continue
        if r['p740x'] >= 90: parts.append('740')
        elif r['p740x'] >= 1: parts.append(f"740 {r['p740x']:.0f} % / 601 {r['p601']:.0f} %")
        else: parts.append(f"{r['ceiling']:.0f}" + (f" ({r['events']} clock events; Table S4 treats it as a trace artefact)" if r['ceiling'] == 265 else ''))
    return ', '.join(parts)


def cell(label, runs, k, traces):
    rows = [r for r in s53_table.collect([os.path.join(RES, x) for x in runs]) if r['k'] == k and r['mode'] in ('N60', 'FG-ASYNC2')]
    out = {'sitting': label, 'k': k}
    for mode in ('N60', 'FG-ASYNC2'):
        rs = [r for r in rows if r['mode'] == mode]
        recs = [job_record(os.path.join(RES, r['run']), r['job'], traces) for r in rs]
        en = [analyse(os.path.join(RES, r['run'], r['job'])) for r in rs]
        mj = []
        for e in en:
            if e.get('mJKept') is None and 'unitsTripped' not in e: mj.append(None)
            elif e.get('mJKept') is None: mj.append('E1 out')
            else: mj.append(e['mJKept'])
        tripped = [e.get('unitsTripped') for e in en if e.get('unitsTripped') and not e['unitsTripped'].startswith('0/')]
        npu = rng([r['npu'] for r in rs])
        out[mode] = {
            'n': len(rs), 'runs': [r['run'] + '/' + r['job'] for r in rs],
            'pair': rng([r['gpuPair'] for r in rs]) + ('' if mode == 'N60' else f' + {npu}'),
            'late': rng([r['latePct'] for r in rs], 2), 'speed': rng([r['speed'] for r in rs], 2),
            'clock': clock_state(recs),
            'batt': rng([x['battStart'] for x in recs] + [x['battMax'] for x in recs]),
            'mj': ('–' if all(m is None for m in mj) else ', '.join('E1 out' if m == 'E1 out' else ('–' if m is None else f'{m:.1f}') for m in mj)),
            'tripped': tripped}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0]); ap.add_argument('--n03', action='store_true'); ap.add_argument('--md')
    a = ap.parse_args()
    traces = Traces(os.path.join(ROOT, 'results/android/perfetto'))
    cells = [cell(lab, runs, k, traces) for k in (192, 256) for lab, runs in SITTINGS]
    extra = [cell(N03[0], N03[1], 192, traces)] if a.n03 else []
    L = ['| k | sitting | native: GPU ms/pair · late % · speed | ASYNC2: GPU ms/pair + NPU · late % · speed | GPU clock MHz (native; ASYNC2), per launch | battery °C, min start – max (native; ASYNC2) | mJ/frame native; ASYNC2 (per launch) |',
         '|---|---|---|---|---|---|---|']
    def line(c):
        n, f = c['N60'], c['FG-ASYNC2']
        return (f"| {c['k']} | {c['sitting']} (n = {n['n']}; {f['n']}) | {n['pair']} · {n['late']} · {n['speed']} | {f['pair']} · {f['late']} · {f['speed']} | "
                f"{n['clock']}; {f['clock']} | {n['batt']}; {f['batt']} | {n['mj']}; {f['mj']} |")
    L += [line(c) for c in cells]
    if extra:
        L += ['', 'Addendum (not one of the six rows): N03 cold-to-warm launches of 2026-12-01, k = 192 only.', '', L[0], L[1]] + [line(c) for c in extra]
    L += ['', 'Jobs per cell:']
    for c in cells + extra:
        for mode in ('N60', 'FG-ASYNC2'):
            L.append(f"- k{c['k']} {c['sitting']} {mode}: " + ', '.join(c[mode]['runs']) + (f" (burst rule tripped units: {', '.join(c[mode]['tripped'])})" if c[mode]['tripped'] else ''))
    text = '\n'.join(L)
    print(text)
    if a.md:
        open(a.md, 'w').write(text + '\n')


if __name__ == '__main__':
    main()
