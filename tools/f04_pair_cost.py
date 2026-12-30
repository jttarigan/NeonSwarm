#!/usr/bin/env python3
"""F04 (RE-20261201-1, revision plan of 2026-12-01): post-reset POCO GPU time per FG pair vs native, every pipeline and k.

Runs tools/s53_table.py's collect() (same definitions: GPU/pair = p50 of the GPU time per rendered frame including the
draws until the next one; native N60 = one frame) on the three 2026-11-25 battery launches and pairs each FG job with
the native job of the SAME launch and k: pair − native (ms), and pair / (2 × native) − 1 (%; negative = the pair costs
less than two native frames). Also lists which (pipeline, k) cells were not run, and the GPU clock p50 per job.
Usage: tools/f04_pair_cost.py [--md out.md] [run dir ...]   (default: the three 11-25 runs)
"""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import s53_table  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = ['2026-11-25T07-55-37Z', '2026-11-25T08-18-08Z', '2026-11-25T08-40-09Z']
MODES = ['FG-SERIAL', 'FG-ASYNC', 'FG-ASYNC2', 'N30']


def rng(v, nd=1, sign=False):
    v = [x for x in v if x is not None]
    if not v: return '–'
    fmt = (lambda x: f'{x:+.{nd}f}') if sign else (lambda x: f'{x:.{nd}f}')
    a, b = min(v), max(v)
    return fmt(a) if round(a, nd) == round(b, nd) else f'{fmt(a)} to {fmt(b)}' if sign else f'{fmt(a)}–{fmt(b)}'


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0]); ap.add_argument('--md'); ap.add_argument('runs', nargs='*')
    a = ap.parse_args()
    runs = a.runs or [os.path.join(ROOT, 'results/android/NeonSwarmResults', r) for r in RUNS]
    rows = s53_table.collect(runs)
    ks = sorted({r['k'] for r in rows})
    nat = {(r['run'], r['k']): r for r in rows if r['mode'] == 'N60'}
    L = ['| k | native N60 GPU ms (clock) | mode | pair GPU ms (clock) | pair − native ms | pair vs 2 × native | late % | speed | n |',
         '|---|---|---|---|---|---|---|---|---|']
    missing, diffs = [], {}
    for k in ks:
        nk = [r for r in rows if r['k'] == k and r['mode'] == 'N60']
        for m in MODES:
            fg = [r for r in rows if r['k'] == k and r['mode'] == m]
            if not fg: missing.append(f'{m} k{k}'); continue
            d = [r['gpuPair'] - nat[(r['run'], k)]['gpuPair'] for r in fg if (r['run'], k) in nat]
            p = [100 * (r['gpuPair'] / (2 * nat[(r['run'], k)]['gpuPair']) - 1) for r in fg if (r['run'], k) in nat]
            if m.startswith('FG-'): diffs.setdefault(m, []).extend(d)
            L.append(f"| {k} | {rng([r['gpuPair'] for r in nk])} ({'/'.join(sorted({str(r['clockMHz']) for r in nk}))}) | {m} | "
                     f"{rng([r['gpuPair'] for r in fg])} ({'/'.join(sorted({str(r['clockMHz']) for r in fg}))}) | {rng(d, 2, True)} | {rng(p, 0, True)} % | "
                     f"{rng([r['latePct'] for r in fg], 2)} | {rng([r['speed'] for r in fg], 2)} | {len(fg)} |")
    allfg = [x for m, v in diffs.items() for x in v]
    L += ['', f"FG pair − native over every FG pipeline and k above: {min(allfg):+.2f} to {max(allfg):+.2f} ms "
              f"(per pipeline: " + '; '.join(f"{m[3:]} {min(v):+.2f} to {max(v):+.2f}" for m, v in diffs.items()) + ').',
          'Not run in these launches: ' + (', '.join(missing) if missing else 'none') + '.']
    text = '\n'.join(L)
    print(text)
    if a.md: open(a.md, 'w').write(text + '\n')


if __name__ == '__main__':
    main()
