#!/usr/bin/env python3
"""F08(b) (RE-20261201-1, revision plan of 2026-12-01): Table 7's policy replay on BOTH window sets.

Table 7 (the study text (s7, not released)) reports fixed modes and threshold policies over all 1500 one-second windows but the
oracles over their 900 feasible windows only. This wrapper runs tools/policy_replay.py's own replay() UNCHANGED, with
its `windows` function wrapped so that the replay sees (a) all windows, (b) only the feasible windows (some selectable
mode on time under the cost table, the oracle's own feasibility test), (c) only the infeasible windows. The oracle over
all 1500 windows is reported with N60 in the infeasible windows (the fallback the threshold policies use, "the rule
stays native"), combined frame-weighted from (b) and (c); late % adds the late frames, the added latency is frame-
weighted, switches are counted per run. No extra switch arises at a seam: the windows before each infeasible run are k = 128,
where only N60 is on time in this cost table, so the oracle is already in N60 there (the switch count agrees: 0.40/min
over 25 min = 0.67/min over the 15 feasible minutes = 10 switches). Values combine the replay's printed 2-decimal
numbers, so the combined oracle row can differ from an exact replay by 0.01.

The cost table is rebuilt with the exact command of the study text (s7, not released) (Supplement G, "Replay commands"):
  policy_replay.py table <four 10-24 session runs + switch run> --power unplugged --no-power 2026-10-24T15-38-00Z
                         --switch-only 2026-10-24T16-16-29Z
  replay ... (GPU-time objective, all modes) and the same with --exclude-modes FG-ASYNC2-LP (energy objective).
Usage: tools/f08_replay_both.py [--md out.md] [--table table.json] [--sessions run,run,...]   (std-lib only; seconds)
The 2026-11-29 rows of Table S14 (RE-20261201-2, R2-09): --table docs/ks/reanalysis/M3-poco-20261129-table.json
--sessions 2026-11-29T10-15-44Z,2026-11-29T10-46-33Z (the M3 cost table, built from those two sessions + the switch run).
Each pass names its objective explicitly (energy pass: energy; GPU pass: gpu), which equals 'auto' for the 10-24 table.
"""
import argparse, contextlib, io, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import policy_replay as pr  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, 'results/android/NeonSwarmResults')
SESSIONS = ['2026-10-24T13-44-57Z', '2026-10-24T14-14-08Z', '2026-10-24T14-46-45Z', '2026-10-24T15-38-00Z']
SWITCH = '2026-10-24T16-16-29Z'
ORIG_WINDOWS = pr.windows
LINE = re.compile(r'^(fixed \S+|oracle|threshold d=\S+ h=\d+|energy-aware)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\d+)$')


def run_replay(table, trace, keep, exclude, lmax, objective='auto'):
    """policy_replay.replay() on the windows for which keep(w) is true; {policy: dict} and the windows used."""
    used = {}

    def patched(trace_dir, window_s):
        summ, cfg, rows, wins = ORIG_WINDOWS(trace_dir, window_s)
        sel = [w for w in wins if keep(w)]
        used['wins'] = sel
        return summ, cfg, rows, sel
    # CC-20261205-2 F3: an empty subset is not replayed
    summ0, cfg0, rows0, wins0 = ORIG_WINDOWS(trace, 1.0)
    if not any(keep(w) for w in wins0):
        return {}, [], '-'
    pr.windows = patched
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            pr.replay(table, [trace], 1.0, 0.01, [lmax], 0.1, 2, False, False, exclude, objective)
    finally:
        pr.windows = ORIG_WINDOWS
    out = {}
    obj = re.search(r'objective: (\S+)', buf.getvalue()).group(1)
    for line in buf.getvalue().splitlines():
        m = LINE.match(line.strip())
        if m:
            v = [None if x == '-' else float(x.rstrip('%')) for x in m.groups()[1:7]]
            out[m.group(1)] = {'mJ': v[0], 'late': v[1], 'lat': v[2], 'swmin': v[4], 'miss': int(m.group(8))}
    return out, used['wins'], obj


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0]); ap.add_argument('--md'); ap.add_argument('--table')
    ap.add_argument('--sessions', help='comma-separated session run ids (default: the four 2026-10-24 sessions)')
    ap.add_argument('--exclude-energy', default='FG-ASYNC2-LP', help='modes left out of the energy objective, comma-separated '
                    '(default FG-ASYNC2-LP = the 10-24 table, whose ASYNC2-LP session failed E2; "" = none, DA-20261205-1 F06)')
    ap.add_argument('--lmax', default='1,3', help='added-latency limits in periods (default 1,3; DA-20261205-1 F06: 1,2,3)')
    ap.add_argument('--n60-feasible', action='store_true', help='also report the windows where N60 itself is on time (DA-20261205-1 Q2)')
    a = ap.parse_args()
    global SESSIONS
    if bool(a.sessions) != bool(a.table):   # CC-20261205-2 F6: never mix a new table with the 10-24 runs, or the reverse
        sys.exit('--table and --sessions go together (the first session must be the N60 trace)')
    if a.sessions: SESSIONS = [s.strip() for s in a.sessions.split(',') if s.strip()]
    if a.table:
        table = json.load(open(a.table))
    else:
        with contextlib.redirect_stderr(io.StringIO()):
            table = pr.build_table([os.path.join(RES, r) for r in SESSIONS + [SWITCH]], False, 1.0, None, 'unplugged', None,
                                   ['2026-10-24T15-38-00Z'], [SWITCH])
    trace = [d for d in pr.job_dirs([os.path.join(RES, SESSIONS[0])]) if 'PRIMER' not in d][0]   # all four traces give identical replays (checked: s7 commands)
    with contextlib.redirect_stderr(io.StringIO()):
        summ, cfg, rows, allw = ORIG_WINDOWS(trace, 1.0)
    period = 1000.0 / float(summ.get('presentRateHz', 60))
    dev = pr.device_of(summ)
    L = []
    exe = [m.strip() for m in a.exclude_energy.split(',') if m.strip()]
    for objective, exclude, objarg in (('energy', exe, 'energy'), ('GPU time', [], 'gpu')):
        cells = {(c['mode'], c['lightLoop']): c for c in table['cells'] if c['device'] == dev and c['mode'] not in exclude}
        modes = sorted({m for m, _ in cells})
        choices = [m for m in modes if m != 'N30']

        def ok(m, w, lmax):
            c = cells.get((m, w['k']))
            return (c is not None and c['lateFrac'] is not None and c['lateFrac'] <= 0.01 and pr.latency(m) <= lmax
                    and c['intervalMsMean'] is not None and c['intervalMsMean'] <= period / 0.99)
        for lmax in [int(x) for x in a.lmax.split(',')]:
            feas = lambda w: any(ok(m, w, lmax) for m in choices)
            nf = sum(1 for w in allw if feas(w))
            res_all, w_all, obj = run_replay(table, trace, lambda w: True, exclude, lmax, objarg)
            res_f, w_f, _ = run_replay(table, trace, feas, exclude, lmax, objarg)
            res_i, w_i, _ = run_replay(table, trace, lambda w: not feas(w), exclude, lmax, objarg)
            Ff = sum(w['frames'] for w in w_f); Fi = sum(w['frames'] for w in w_i)
            n60i = res_i.get('fixed N60')   # CC-20261205-2 F3: None when there is no infeasible window
            L.append(f'\n### Objective: {objective} (printed by policy_replay: `{obj}`), excluded modes: {", ".join(exclude) or "none"}, Lmax = {lmax}\n')
            L.append(f'Windows: all {len(w_all)}; feasible {len(w_f)} (counted here: {nf}); infeasible {len(w_i)}. '
                     f'Replayed modes: {", ".join(modes)} (N30 not selectable).\n')
            L.append('| policy | mJ/frame, all windows | late %, all | mJ/frame, feasible | late %, feasible | added latency (periods) all / feasible | switches/min all / feasible | windows on time (predicted) all / feasible |')
            L.append('|---|---:|---:|---:|---:|---:|---:|---:|')
            for name in res_all:
                ra = res_all[name]; rf = res_f.get(name) or {'mJ': None, 'late': None, 'lat': None, 'swmin': None, 'miss': 0}
                if name == 'oracle':
                    # all windows = oracle on feasible + N60 on infeasible (fallback); CC-20261205-2 F3: empty subsets
                    if not w_i: mj, late, lat, sw = rf['mJ'], rf['late'], rf['lat'], rf['swmin']
                    elif not w_f: mj, late, lat, sw = n60i['mJ'], n60i['late'], n60i['lat'], 0.0
                    else:
                        mj = (rf['mJ'] * Ff + n60i['mJ'] * Fi) / (Ff + Fi) if rf['mJ'] is not None and n60i['mJ'] is not None else None
                        late = (rf['late'] * Ff + n60i['late'] * Fi) / (Ff + Fi)
                        lat = (rf['lat'] * Ff + n60i['lat'] * Fi) / (Ff + Fi)
                        sw = rf['swmin'] * len(w_f) / len(w_all)
                    ont = f'{len(w_f)}/{len(w_all)} / {len(w_f)}/{len(w_f)}'
                    label = 'oracle (all = feasible + N60 fallback)'
                    miss_note = f" [policy_replay over all: {ra['mJ']} mJ with {ra['miss']} windows missing]"
                else:
                    mj, late, lat, sw = ra['mJ'], ra['late'], ra['lat'], ra['swmin']
                    label, miss_note = name, ''
                    if name.startswith('fixed '):
                        m = name.split(' ', 1)[1]
                        ont = (f"{sum(1 for w in w_all if ok(m, w, 99))}/{len(w_all)} / "
                               f"{sum(1 for w in w_f if ok(m, w, 99))}/{len(w_f)}")
                    else:
                        ont = 'see note'
                f = lambda v, d=2: '–' if v is None else f'{v:.{d}f}'
                L.append(f"| {label}{miss_note} | {f(mj)} | {f(late)} | {f(rf['mJ'])} | {f(rf['late'])} | {f(lat)} / {f(rf['lat'])} | "
                         f"{f(sw)} / {f(rf['swmin'])} | {ont} |")
            if res_f.get('oracle'): L.append(f"\nOracle on the feasible windows: {res_f['oracle']['miss']} windows missing (CC-20261205-2 F4; must be 0).")
            if a.n60_feasible:
                feas60 = lambda w: ok('N60', w, lmax)
                res_n, w_n, _ = run_replay(table, trace, feas60, exclude, lmax, objarg)
                L.append(f'\nN60-feasible windows (N60 itself on time): {len(w_n)} of {len(w_all)}.\n')
                L.append('| policy | mJ/frame | late % | added latency (periods) | switches/min | windows missing |')
                L.append('|---|---:|---:|---:|---:|---:|')
                g = lambda v, d=2: '–' if v is None else f'{v:.{d}f}'
                for name, r in res_n.items():
                    L.append(f"| {name} | {g(r['mJ'])} | {g(r['late'])} | {g(r['lat'])} | {g(r['swmin'])} | {r['miss']} |")
    head = ['# F08(b): Table 7 on both window sets (all 1500, feasible 900)', '',
            'Serves the revision plan of 2026-12-01, item F08 (b). Generated 2026-12-01 by `tools/f08_replay_both.py`, which runs',
            "`tools/policy_replay.py`'s replay() unchanged over three window subsets of the N60 session trace",
            f'`{os.path.relpath(trace, ROOT)}` (the four session traces replay identically; checked by running the',
            "documented commands of the study text (s7, not released) lines 176-180 on all four, which reproduce Table 7: N60 43.68, FG-ASYNC",
            '81.41, FG-ASYNC-LP 65.90, ASYNC2-LP –, oracle 35.83 (energy) / 45.71 (GPU time, Lmax ≥ 2), threshold and energy-aware 43.68).',
            '', '**Modes actually replayed (four, from the four 10-24 session traces):** N60, FG-ASYNC (SUSTAINED_SPEED),',
            'FG-ASYNC-LP (ASYNC, LOW_POWER), FG-ASYNC2-LP (ASYNC2, LOW_POWER). FG-ASYNC2-LP has no energy cells (its session failed',
            'the E2 level test: `--no-power 2026-10-24T15-38-00Z`), so the energy objective runs without it. No SERIAL mode, no',
            'ASYNC2 SUSTAINED, no N30 is in the cost table. The cost table comes from the four sessions (`policy_replay.py table`),',
            'not from Table S10; the switch run 2026-10-24T16-16-29Z gives only the switch cost.', '',
            'Feasible window = some selectable mode is on time there under the cost table (late ≤ 1 %, speed ≥ 0.99, latency ≤ Lmax):',
            'the oracle\'s own test. "Windows on time" = predicted from the cost table (ok at any latency), not observed. Threshold',
            'and energy-aware rows equal fixed N60 on every set (they never leave N60); their windows on time are N60\'s.']
    if a.sessions or a.table:
        head = [f'# Policy replay on both window sets ({len(allw)} windows)', '',
                f'Generated {__import__("datetime").date.today()} by `tools/f08_replay_both.py` (policy_replay.replay() unchanged) over window subsets of',
                f'the trace `{os.path.relpath(trace, ROOT)}`; cost table `{a.table or "built from the sessions"}`; sessions {", ".join(SESSIONS)}.',
                f'Energy objective excludes: {", ".join(exe) or "none"}. Lmax: {a.lmax}. Replayed modes: {", ".join(modes)} (N30 not selectable).',
                'Feasible window = some selectable mode is on time there under the cost table (late ≤ 1 %, speed ≥ 0.99, latency ≤ Lmax).',
                'Windows are 1-s simulation-time windows of the schedule; "windows on time" are predicted from the cost table, not observed.']
    text = '\n'.join(head + L)
    print(text)
    if a.md: open(a.md, 'w').write(text + '\n')


if __name__ == '__main__':
    main()
