#!/usr/bin/env python3
"""F11 (RE-20261201-1, revision plan of 2026-12-01): energy cells with and without the frozen burst rule (§4.3).

The paper promises (s3-s4 §4.3) "results are shown with and without [the rule] where it changes a cell". This tool
computes both for every cell the rule touches. Power = time integral of the logged power over the measure phase,
sample and hold (the ks_reanalysis / policy_replay definition, AS02); mJ per frame = power x mean callback interval.
"With the rule" = the paper's population; "without" = every launch / unit the rule (or run.json) left out put back in.

  A  short launches, whole-launch rule (tools/energy_rule.py evaluate()): Table 5 (copies only, blend v1), Table 6
     (blend v1 ASYNC / SERIAL / control, LOW_POWER and SUSTAINED) and Table S9 (preference launches). Per launch the
     rule verdict and the run.json `rejected` note are printed; cells as in the paper (median [range] of W over
     launches, mode - control paired within launch; Table 6: ranges of W and mJ).
  B  long launches, per-unit rule (energy_rule.tripped_frames; addendum 2026-10-26): Table 7's four 10-24 sessions
     per content level k (all frames vs kept frames; the ASYNC2 LOW_POWER session was dropped whole by E2), Table S10's
     launch per job (ks_reanalysis analyse(): mJAll vs mJKept), and the 2026-11-29 M1 (P1) and M3 (P3) launches.
Usage: tools/f11_burst_rule.py [--md out.md]   (std-lib only; reads results/android/NeonSwarmResults; ~1 min)
"""
import argparse, csv, json, math, os, statistics, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from energy_rule import evaluate, tripped_frames  # noqa: E402
from ks_reanalysis import analyse  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, 'results/android/NeonSwarmResults')

T5 = {'copies only': ['2026-09-19T04-57-14Z', '2026-09-19T04-59-47Z', '2026-09-19T05-02-20Z', '2026-09-19T05-10-33Z'],
      'blend v1': ['2026-09-19T04-42-19Z', '2026-09-19T04-44-52Z', '2026-09-19T04-47-25Z', '2026-09-19T04-53-35Z',
                   '2026-09-19T05-06-53Z'],
      'FUSION': ['2026-10-03T11-31-20Z', '2026-10-03T11-34-07Z', '2026-10-03T11-36-53Z']}
T6 = {'LOW_POWER': ['2026-10-04T17-49-11Z', '2026-10-04T17-58-46Z', '2026-10-16T06-05-26Z', '2026-10-16T06-14-56Z',
                    '2026-10-16T06-19-34Z'],
      'SUSTAINED': ['2026-10-04T17-54-11Z', '2026-10-04T18-03-48Z', '2026-10-16T06-10-20Z']}
S9 = ['2026-10-03T18-17-56Z', '2026-10-03T18-21-26Z', '2026-10-03T18-25-15Z', '2026-10-03T18-28-44Z',
      '2026-10-03T18-32-32Z', '2026-10-03T18-36-02Z', '2026-10-04T17-08-55Z', '2026-10-04T17-15-11Z',
      '2026-10-04T17-18-41Z', '2026-10-04T17-27-38Z', '2026-10-04T17-31-09Z', '2026-10-04T17-35-03Z',
      '2026-10-04T17-38-33Z', '2026-10-04T17-42-02Z', '2026-10-04T17-45-32Z']
SESSIONS = {'N60': '2026-10-24T13-44-57Z', 'FG-ASYNC SUSTAINED': '2026-10-24T14-14-08Z',
            'FG-ASYNC LOW_POWER': '2026-10-24T14-46-45Z', 'FG-ASYNC2 LOW_POWER': '2026-10-24T15-38-00Z'}
S10 = '2026-10-24T13-22-36Z'
M1 = ['2026-11-29T09-48-14Z', '2026-11-29T09-54-56Z', '2026-11-29T10-01-52Z', '2026-11-29T10-08-48Z']   # last = P2 (FrameTimeline)
M3 = {'N60': '2026-11-29T10-15-44Z', 'FG-ASYNC2 SUSTAINED': '2026-11-29T10-46-33Z'}


def num(s):
    try:
        v = float(s)
        return None if math.isnan(v) else v
    except (TypeError, ValueError):
        return None


def energy(rows, bad=frozenset()):
    """(W all, W kept, mJ all, mJ kept, s excluded): sample-and-hold integral as tools/ks_reanalysis.py analyse()."""
    e_all = t_all = e_k = t_k = 0.0; last_w = last_p = last_f = None; excl = 0.0; ints_a, ints_k = [], []
    for r in rows:
        w = num(r['wall_s']); f = int(r['frame']); is_bad = f in bad
        if last_f is not None and f != last_f + 1: last_w = last_p = None   # a gap (rows of another k): restart
        last_f = f
        if last_w is not None and w is not None:
            dt = w - last_w
            if is_bad: excl += dt
            if last_p is not None and dt > 0:
                e_all += last_p * dt; t_all += dt
                if not is_bad: e_k += last_p * dt; t_k += dt
        last_w = w; last_p = num(r.get('power_w'))
        iv = num(r.get('present_interval_ms'))
        if iv:
            ints_a.append(iv)
            if not is_bad: ints_k.append(iv)
    pa = e_all / t_all if t_all else None; pk = e_k / t_k if t_k else None
    ma = statistics.fmean(ints_a) if ints_a else None; mk = statistics.fmean(ints_k) if ints_k else None
    return pa, pk, (pa * ma if pa and ma else None), (pk * mk if pk and mk else None), excl


def measure_rows(job_dir):
    return [r for r in csv.DictReader(open(os.path.join(job_dir, 'frames.csv'), newline='')) if r['phase'] == 'measure']


def launch_jobs(run):
    d = os.path.join(RES, run)
    out = {}
    for j in sorted(os.listdir(d)):
        if j[:2].isdigit() and 'PRIMER' not in j and os.path.exists(os.path.join(d, j, 'frames.csv')):
            name = j.split('-', 1)[1]
            kind = 'ASYNC' if name.endswith('-fg-async') else 'mode' if name.endswith('-fg') or name.endswith('-fgnet') else 'control'
            pa, _, mja, _, _ = energy(measure_rows(os.path.join(d, j)))
            late = sum(r.get('long_frame') == '1' for r in measure_rows(os.path.join(d, j)))
            out[kind] = {'W': pa, 'mJ': mja, 'late': late, 'job': j}
    return out


def med_rng(v, nd=3):
    v = [x for x in v if x is not None]
    if not v: return '–'
    return f'{statistics.median(v):.{nd}f} [{min(v):.{nd}f}–{max(v):.{nd}f}]'


def rng(v, nd=2):
    v = [x for x in v if x is not None]
    if not v: return '–'
    return f'{min(v):.{nd}f}' if round(min(v), nd) == round(max(v), nd) else f'{min(v):.{nd}f}–{max(v):.{nd}f}'


def verdict(run, ev):
    L = ev.get(run, {})
    man = L.get('manual')
    rule = 'REJECT (' + '; '.join(x.split(':')[0] for x in L.get('reasons', [])) + ')' if L.get('reasons') else 'ok'
    return rule, (str(man)[:60] if man else '–')


VARIANTS = (('with the rule (paper)', lambda L: not L['reasons'] and not L['manual']),
            ('without the rule (run.json rejections kept)', lambda L: not L['manual']),
            ('every launch', lambda L: True))


def part_a(ev):
    L = ['## A. Short launches: whole-launch rule (Tables 5, 6, S9)', '',
         'Three populations: (1) the paper\'s (rule + run.json `rejected`), (2) without the rule but keeping the manual',
         'run.json rejections (the rule "only adds rejections"), (3) every launch. Where (1) = (2) the rule changes nothing.', '']
    L += ['| table | launch | rule verdict (energy_rule.py) | run.json rejected | mode/ASYNC job W | control W |', '|---|---|---|---|---|---|']
    for name, runs in list(T5.items()) + [(f'T6 {k}', v) for k, v in T6.items()]:
        for r in runs:
            j = launch_jobs(r); rv, man = verdict(r, ev)
            mode = j.get('mode') or j.get('ASYNC')
            L.append(f"| {name} | {r} | {rv} | {man} | {mode['W']:.3f} | {j['control']['W']:.3f} |")
    hdr = ' | '.join(v[0] for v in VARIANTS)
    L += ['', '### Table 5 (n · mode W · control W · mode − control; W median [range] over launches, pairs within launch)', '',
          f'| row | {hdr} |', '|---|---|---|---|']
    for name, runs in T5.items():
        cells = []
        for _, keep in VARIANTS:
            js = [launch_jobs(r) for r in runs if keep(ev[r])]
            m = [x['mode']['W'] for x in js]; c = [x['control']['W'] for x in js]
            cells.append(f"{len(js)} · {med_rng(m)} · {med_rng(c)} · {med_rng([a - b for a, b in zip(m, c)])}")
        L.append(f'| {name} | ' + ' | '.join(cells) + ' |')
    L += ['', '### Table 6 (n · W · late · mJ/frame; ranges over launches)', '', f'| preference | pipeline | {hdr} |', '|---|---|---|---|---|']
    for pref, runs in T6.items():
        for kind, lab in (('ASYNC', 'ASYNC'), ('mode', 'SERIAL'), ('control', 'control')):
            cells = []
            for _, keep in VARIANTS:
                js = [launch_jobs(r)[kind] for r in runs if keep(ev[r])]
                cells.append(f"{len(js)} · {rng([x['W'] for x in js])} · {rng([x['late'] for x in js], 0)} · {rng([x['mJ'] for x in js], 1)}")
            L.append(f'| {pref} | {lab} | ' + ' | '.join(cells) + ' |')
    L += ['', '### Table S9 (blend v1, SERIAL; preference and burst hint from run.json)', '',
          '| launch | preference | burst hint | rule | run.json rejected | blend W | control W | blend − control |', '|---|---|---|---|---|---|---|---|']
    groups = {}
    for r in S9:
        m = json.load(open(os.path.join(RES, r, 'run.json')))
        j = launch_jobs(r); rv, man = verdict(r, ev)
        pref, burst = m.get('fgPreference'), m.get('fgBurst')
        # the paper's rows: SUSTAINED (default, burst hint on or unset), SUSTAINED burst off, LOW_POWER, FAST_SINGLE_ANSWER
        row = {'sustained': 'SUSTAINED_SPEED (default)' if str(burst).lower() != 'false' else 'SUSTAINED, burst off',
               'lowpower': 'LOW_POWER', 'fast': 'FAST_SINGLE_ANSWER'}[pref]
        groups.setdefault(row, []).append((ev[r], j))
        L.append(f"| {r} | {pref} | {burst} | {rv} | {man} | {j['mode']['W']:.3f} | {j['control']['W']:.3f} | {j['mode']['W'] - j['control']['W']:+.3f} |")
    L += ['', f'| Table S9 row (n · blend − control median [range]) | {hdr} |', '|---|---|---|---|']
    for row in ('SUSTAINED_SPEED (default)', 'SUSTAINED, burst off', 'LOW_POWER', 'FAST_SINGLE_ANSWER'):
        cells = []
        for _, keep in VARIANTS:
            d = [j['mode']['W'] - j['control']['W'] for e, j in groups[row] if keep(e)]
            cells.append(f'{len(d)} · {med_rng(d, 2)}')
        L.append(f'| {row} | ' + ' | '.join(cells) + ' |')
    return L


def per_k(job_dir):
    rows = measure_rows(job_dir)
    bad, n_units, n_bad = tripped_frames(os.path.join(job_dir, 'frames.csv'))
    out = {}
    for k in sorted({int(r.get('light_loop') or 0) for r in rows}):
        rk = [r for r in rows if int(r.get('light_loop') or 0) == k]
        # sample-and-hold within each contiguous run of k frames (the first interval of each run is dropped)
        pa, pk, mja, mjk, excl = energy(rk, bad)
        out[k] = (mja, mjk, excl, len(rk))
    return out, n_units, n_bad


def part_b():
    L = ['', '## B. Long launches: per-unit rule (Table 7 sessions, Table S10, 2026-11-29 M1/M3)', '',
         '### Table 7 sessions (2026-10-24), mJ per frame per content level k: all frames / kept frames (excluded s)', '',
         '| session | units tripped | k = 0 | k = 64 | k = 128 | k = 192 | k = 256 | fixed-mode replay equivalent all / kept | whole session all / kept (ks_reanalysis) |',
         '|---|---|---|---|---|---|---|---|---|']
    for name, run in list(SESSIONS.items()):
        jd = [os.path.join(RES, run, j) for j in sorted(os.listdir(os.path.join(RES, run))) if 'sched256' in j][0]
        pk, n_units, n_bad = per_k(jd)
        a = analyse(jd)
        cells = [f"{pk[k][0]:.1f} / {pk[k][1]:.1f} ({pk[k][2]:.0f} s)" if k in pk and pk[k][1] else
                 (f"{pk[k][0]:.1f} / – ({pk[k][2]:.0f} s)" if k in pk else '–') for k in (0, 64, 128, 192, 256)]
        whole = f"{a.get('mJAll'):.1f} / {a.get('mJKept'):.1f}" if a.get('mJAll') and a.get('mJKept') else f"{a.get('mJAll')} / {a.get('mJKept')}"
        ks = [k for k in (0, 64, 128, 192, 256) if k in pk]
        wa = sum(pk[k][0] * pk[k][3] for k in ks) / sum(pk[k][3] for k in ks)
        wk = (sum(pk[k][1] * pk[k][3] for k in ks) / sum(pk[k][3] for k in ks)) if all(pk[k][1] for k in ks) else None
        rep = f"{wa:.1f} / {wk:.1f}" if wk else f"{wa:.1f} / –"
        L.append(f"| {name} `{run}` | {n_bad}/{n_units} | " + ' | '.join(cells) + f' | {rep} | {whole} |')
    L.append('\nFG-ASYNC2 LOW_POWER (`2026-10-24T15-38-00Z`) is dropped whole by E2 (PRIMER level, `energy_rule.py --units` on the '
             'four sessions; `--no-power` in the replay command), so "with the rule" it has no energy at all; "without" = the all-frames column.\n'
             'Kept per-k values equal the cost-table cells of `policy_replay.py table` (Table 7\'s replay input) to 0.1 mJ; the '
             '"fixed-mode replay equivalent" is their frame-weighted mean, which is what Table 7\'s fixed rows print (N60 43.7, '
             'FG-ASYNC SUSTAINED 81.4, FG-ASYNC LOW_POWER 65.9).')
    L += ['', f'### Table S10 launch `{S10}` (per job; ks_reanalysis analyse())', '',
          '| job | units tripped | mJ all | mJ kept | excluded s |', '|---|---|---|---|---|']
    for j in sorted(os.listdir(os.path.join(RES, S10))):
        if not j[:2].isdigit() or 'PRIMER' in j: continue
        a = analyse(os.path.join(RES, S10, j))
        flag = '' if str(a.get('unitsTripped', '0/')).startswith('0/') else ' **(rule changes this cell)**'
        L.append(f"| {j}{flag} | {a.get('unitsTripped')} | {a['mJAll']:.1f} | {('%.1f' % a['mJKept']) if a.get('mJKept') else '– (all excluded)'} | {a.get('excludedS', 0):.0f} |")
    L += ['', '### 2026-11-29 M1 (P1, three launches; P2 = 10-08-48Z, FrameTimeline launch, not in the M1 table) and M3 (P3 sessions)', '',
          '| launch | job | units tripped | mJ all | mJ kept |', '|---|---|---|---|---|']
    for run in M1:
        for j in sorted(os.listdir(os.path.join(RES, run))):
            if not j[:2].isdigit() or 'PRIMER' in j: continue
            a = analyse(os.path.join(RES, run, j))
            flag = '' if str(a.get('unitsTripped', '0/')).startswith('0/') else ' **(rule changes this cell)**'
            L.append(f"| {run} | {j}{flag} | {a.get('unitsTripped')} | {a['mJAll']:.1f} | {('%.1f' % a['mJKept']) if a.get('mJKept') else '– (all excluded)'} |")
    for name, run in M3.items():
        jd = [os.path.join(RES, run, j) for j in sorted(os.listdir(os.path.join(RES, run))) if 'sched256' in j][0]
        a = analyse(jd)
        L.append(f"| {run} ({name} session) | {os.path.basename(jd)} | {a.get('unitsTripped')} | {a['mJAll']:.1f} | {a['mJKept']:.1f} |")
    return L


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0]); ap.add_argument('--md'); a = ap.parse_args()
    ev = evaluate(RES)
    text = '\n'.join(part_a(ev) + part_b())
    print(text)
    if a.md: open(a.md, 'w').write(text + '\n')


if __name__ == '__main__':
    main()
