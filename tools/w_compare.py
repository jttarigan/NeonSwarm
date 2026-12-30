#!/usr/bin/env python3
"""W1-W5 original vs repeat set on the x6p, by docs/ks/PREREG_W_REPEAT_20261203.md (frozen) and the Analysis rules of
docs/ks/PROTOCOL_POCO_20261203.md. Std-lib only, CPU only, writes nothing but stdout.

  python3 tools/w_compare.py idle  <sets.json>                          idle-check table of both sets (no power column is read)
  python3 tools/w_compare.py power <sets.json> --set original           one set
  python3 tools/w_compare.py power <sets.json> --set both --unblind "<who said yes, when>"
The repeat set's power is refused without --unblind: the read is the author's decision.

Power = time integral of the logged readings (ks_reanalysis.analyse powerAllW). mode - control is paired inside the launch. A launch
is rejected whole on E1 (any non-PRIMER job) or E2 (PRIMER median > lowest PRIMER median of THIS SET's 15 launches + 0.4 W). Results
are printed with every launch and without the rejected ones; the agreement test is run on both.
Agree (prereg 4) = the two ranges overlap AND |median diff| < 0.10 W AND same sign (sign test skipped when both medians are within
+-0.06 W of zero). Sets are never pooled. Primary set (prereg 2, user's decision A): original.
LOW_POWER usable (W3 modes) = late <= 1 % and speed >= 0.99 in every launch."""
import argparse, json, os, statistics, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import energy_rule as er                       # noqa: E402
from ks_reanalysis import analyse              # noqa: E402
import need_data                               # noqa: E402

CONTROL = 'S2P2-r30p60'
AGREE_W, ZERO_W = 0.10, 0.06
BLOCKS = ('W1', 'W2', 'W3', 'W4', 'W5')


def load_sets(path):
    d = json.load(open(path)); root = d['root']
    for s in ('original', 'repeat'):
        items = [x[0] for x in d[s]]; runs = [x[1] for x in d[s]]
        if len(runs) != 15 or len(set(runs)) != 15: raise SystemExit(f'{s}: needs 15 different launches, has {len(set(runs))}')
        if {i.split(':')[0] for i in items} != set(BLOCKS): raise SystemExit(f'{s}: blocks {sorted(set(i.split(":")[0] for i in items))}')
        n = {b: sum(i.split(':')[0] == b for i in items) for b in BLOCKS}
        if set(n.values()) != {3}: raise SystemExit(f'{s}: launches per block {n}, needs 3 each')
    if [x[0] for x in d['original']] != [x[0] for x in d['repeat']]: raise SystemExit('the two sets have different item orders')
    if {x[1] for x in d['original']} & {x[1] for x in d['repeat']}: raise SystemExit('a run is in both sets')
    return root, d


def man(rd): return json.load(open(os.path.join(rd, 'run.json')))


def jobs(rd):
    """{test id: job dir} of one launch, PRIMER apart."""
    out, prim = {}, None
    for j in sorted(os.listdir(rd)):
        if not os.path.exists(os.path.join(rd, j, 'frames.csv')): continue
        t = j.split('-', 1)[-1]
        if t == 'PRIMER': prim = os.path.join(rd, j)
        elif t in out: raise SystemExit(f'{rd}: job {t} twice')
        else: out[t] = os.path.join(rd, j)
    return out, prim


def check_config(root, d, names):
    """The repeat must be the same test: same item, suite, rotation, launch arguments, build; energy session, not rejected."""
    keys = ('rePhase', 'suite', 'rotatedBy', 'fgPreference', 'fgBurst', 'fgAblation', 'fgDevice', 'primer', 'launchArgs')
    sig = {}
    for s in names:
        for k, (item, run) in enumerate(d[s]):
            m = man(os.path.join(root, run))
            if m.get('rejected'): raise SystemExit(f'{run}: marked rejected ({m["rejected"]})')
            if not m.get('energySession'): raise SystemExit(f'{run}: not an energy session')
            js, prim = jobs(os.path.join(root, run))
            if prim is None: raise SystemExit(f'{run}: no PRIMER')
            if set(js) != set(m['suite']): raise SystemExit(f'{run}: jobs {sorted(js)} differ from its suite {m["suite"]}')
            sums = {j: json.load(open(os.path.join(j, 'summary.json'))) for j in list(js.values()) + [prim]}
            b = {x['build']['gitSha'] for x in sums.values()}
            for j, x in sums.items():
                for w in ('stateStart', 'stateEnd'):
                    z = x.get(w) or {}
                    if str(z.get('batteryState')).lower() != 'unplugged': raise SystemExit(f'{run} {os.path.basename(j)}: {w} battery {z.get("batteryState")}')
                if x.get('interruptions'): raise SystemExit(f'{run} {os.path.basename(j)}: interruptions {x["interruptions"]}')
            if (sums[prim].get('stateStart') or {}).get('thermalState') != 0: raise SystemExit(f'{run}: thermal status at launch start not 0')
            if m['rePhase'] != item: raise SystemExit(f'{run}: rePhase {m["rePhase"]} vs item {item}')
            if m.get('rotatedBy') != int(item.split(':')[1]): raise SystemExit(f'{run}: rotated by {m.get("rotatedBy")}, item {item}')
            v = tuple(json.dumps(m.get(q), sort_keys=True) for q in keys) + (tuple(sorted(b)),)
            if k in sig and sig[k][0] != v: print(f'CONFIG DIFFERS at item {k} {item}: {sig[k][1]} vs {run}'); raise SystemExit(1)
            sig.setdefault(k, (v, run))


def burst(root, rows):
    """{run: reason or None}: E1 in any non-PRIMER job, E2 against this set's lowest PRIMER median."""
    prim, why = {}, {}
    for _, run in rows:
        js, p = jobs(os.path.join(root, run)); why[run] = []
        for t, j in js.items():
            v = er.battery_samples(os.path.join(j, 'frames.csv'))
            if len(v) < er.MIN_SAMPLES: raise SystemExit(f'{run} {t}: {len(v)} battery samples')
            _, total, longest = er.burst_stats(v)
            if longest >= er.RUN_SAMPLES or total >= er.TOTAL_SAMPLES: why[run].append(f'E1 {t} {total}/{longest}')
        v = er.battery_samples(os.path.join(p, 'frames.csv'))
        if len(v) < er.MIN_SAMPLES: raise SystemExit(f'{run} PRIMER: {len(v)} battery samples')
        prim[run] = statistics.median(v)
    ref = min(prim.values())
    for r, p in prim.items():
        if p > ref + er.DELTA_W: why[r].append(f'E2 {p:.2f} vs {ref:.2f} W')
    return why


def analyse_set(root, rows):
    """{block: {mode: [{run, d (W vs control), p, pc, late, speed}]}}"""
    out = {}
    for item, run in rows:
        js, _ = jobs(os.path.join(root, run)); b = item.split(':')[0]
        a = {t: analyse(j) for t, j in js.items()}
        for t, x in a.items():
            if x is None or x.get('powerAllW') is None: raise SystemExit(f'{run} {t}: no power')
        c = a.get(CONTROL)
        if c is None: raise SystemExit(f'{run}: no control job')
        for t, x in a.items():
            if t == CONTROL: continue
            if x['latePct'] is None or x['simSpeed'] is None: raise SystemExit(f'{run} {t}: no late or speed')
            out.setdefault(b, {}).setdefault(t, []).append(
                {'run': run, 'd': x['powerAllW'] - c['powerAllW'], 'p': x['powerAllW'], 'pc': c['powerAllW'],
                 'late': x['latePct'], 'speed': x['simSpeed']})
    return out


def summary(v):
    return {'n': len(v), 'min': min(v), 'med': statistics.median(v), 'max': max(v)} if v else None


def agree(a, b):
    """prereg rule 4; a, b = summaries. Returns (bool, reasons it fails)."""
    why = []
    if max(a['min'], b['min']) > min(a['max'], b['max']): why.append('ranges do not overlap')
    if abs(a['med'] - b['med']) >= AGREE_W: why.append(f'median gap {abs(a["med"] - b["med"]):.3f} W')
    small = abs(a['med']) <= ZERO_W and abs(b['med']) <= ZERO_W
    sg = lambda x: (x > 0) - (x < 0)
    if not small and sg(a['med']) != sg(b['med']): why.append('medians differ in sign')
    return not why, why


def fm(s): return 'n=0' if s is None else f"{s['med']:+.3f} [{s['min']:+.3f}, {s['max']:+.3f}] n={s['n']}"


def usable(rows): return all(r['late'] <= 1.0 and r['speed'] >= 0.99 for r in rows)


def cmd_power(root, d, which):
    names = ['original', 'repeat'] if which == 'both' else [which]
    check_config(root, d, ['original', 'repeat'] if which != 'original' else names)
    res, rej = {}, {}
    for s in names:
        rej[s] = burst(root, d[s]); res[s] = analyse_set(root, d[s])
        bad = [r for r, w in rej[s].items() if w]
        print(f'{s}: {len(bad)} of 15 launches burst-rejected' + ''.join(f'\n  {r}: {"; ".join(rej[s][r])}' for r in bad))
        w = [x['pc'] for m in res[s].values() for v in m.values() for x in v]
        print(f'{s}: control jobs {min(w):.3f}-{max(w):.3f} W')
    n_dis = {k: 0 for k in ('all', 'kept')}; n_use = 0
    for b in BLOCKS:
        print(f'\n{b}')
        for t in sorted({t for s in names for t in res[s].get(b, {})}):
            for keep in ('all', 'kept'):
                cell = {}
                for s in names:
                    rows = [x for x in res[s][b].get(t, []) if keep == 'all' or not rej[s][x['run']]]
                    cell[s] = summary([x['d'] for x in rows])
                line = f'  {t:<32} {keep:<4} ' + ' | '.join(f'{s}: {fm(cell[s])}' for s in names)
                if len(names) == 2 and all(cell.values()):
                    ok, why = agree(cell['original'], cell['repeat'])
                    n_dis[keep] += not ok
                    line += '  AGREE' if ok else '  DISAGREE: ' + ', '.join(why)
                elif len(names) == 2: line += '  no verdict: a set has no launch left'; n_dis[keep] += 1
                print(line)
            # late and speed are pacing: over every launch, never filtered by the burst rule
            u = {}
            for s in names:
                rows = res[s][b].get(t, [])
                u[s] = usable(rows) if rows else None
                extra = f'  LOW_POWER {"usable" if u[s] else "NOT usable"}' if b == 'W3' else ''
                print(f'      {s:<9}late max {max(x["late"] for x in rows):.2f} %  speed min {min(x["speed"] for x in rows):.3f}{extra}')
            if b == 'W3' and len(names) == 2:
                same = u['original'] == u['repeat']; n_use += not same
                print(f'      LOW_POWER verdict: {"AGREE" if same else "DISAGREE"}')
    if len(names) == 2: print(f'\ncells that do not agree: all launches {n_dis["all"]}, without rejected {n_dis["kept"]}; LOW_POWER verdicts that differ {n_use}')


def cmd_idle(root, d):
    gone = [r for s in ('original', 'repeat') for _, r in d[s] if not os.path.exists(os.path.join(root, r, 'idle_baseline.json'))]
    if gone: need_data.stop(f'idle_baseline.json missing in {len(gone)} of 30 launches, first {gone[0]}')
    print('set, item, run, clean, consumers total mAh/min, system uid 1000, largest offender mAh/min, battery C start -> end')
    for s in ('original', 'repeat'):
        for item, run in d[s]:
            rd = os.path.join(root, run); ib = os.path.join(rd, 'idle_baseline.json')
            if not os.path.exists(ib): print(f'{s}, {item}, {run}, NO IDLE FILE'); continue
            x = json.load(open(ib)); off = x.get('offenders') or []
            tot = sum(c['mAhPerMin'] for c in x.get('consumers', [])); sys_ = sum(c['mAhPerMin'] for c in x.get('consumers', []) if str(c.get('uid')) == '1000')
            top = max(off, key=lambda o: o.get('mAhPerMin', 0), default=None)
            t = [None, None]
            js, prim = jobs(rd); seq = [prim] + [js[k] for k in sorted(js, key=lambda k: os.path.basename(js[k]))]
            for q, e in ((0, seq[0]), (1, seq[-1])):
                import csv
                with open(os.path.join(e, 'frames.csv'), newline='') as f:
                    tv = [float(r['battery_temp_c']) for r in csv.DictReader(f) if r['phase'] == 'measure' and r.get('battery_temp_c')]
                t[q] = tv[0 if q == 0 else -1] if tv else None
            print(f"{s}, {item}, {run}, {x.get('clean')}, {tot:.2f}, {sys_:.2f}, "
                  f"{(top['package'] + ' ' + format(top['mAhPerMin'], '.2f')) if top else '-'}, {t[0]} -> {t[1]}")


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('cmd', choices=('idle', 'power')); ap.add_argument('sets')
    ap.add_argument('--set', choices=('original', 'repeat', 'both'), default='original'); ap.add_argument('--unblind', default='')
    a = ap.parse_args()
    if not os.path.isfile(a.sets): need_data.stop(f'no such file: {a.sets}')
    root, d = load_sets(a.sets)
    need_data.need_frames([os.path.join(root, r) for s in ('original', 'repeat') for _, r in d[s]])
    if a.cmd == 'idle': return cmd_idle(root, d)
    if a.set != 'original':
        if not a.unblind.strip(): raise SystemExit('REFUSED: the repeat set is blind; --unblind "<who said yes, when>" needs the author\'s decision')
        print('UNBLINDED:', a.unblind)
    cmd_power(root, d, a.set)


if __name__ == '__main__': main()
