#!/usr/bin/env python3
"""Fixture test of w_compare.py. No repeat-set power is read: each fixture "repeat" is a COPY of the original launches with known
edits. Usage: python3 tools/w_compare_test.py <sets.json> <scratch dir>"""
import csv, json, os, shutil, subprocess, sys
sets, scratch = sys.argv[1:3]
d = json.load(open(sets)); root = d['root']


def make(name, edit):
    """Copy the 15 originals as run ids 2099-..; edit(item, test, row, n_row) changes a frames.csv row in place."""
    out = os.path.join(scratch, name); shutil.rmtree(out, ignore_errors=True); os.makedirs(out); new = []
    for k, (item, run) in enumerate(d['original']):
        rid = f'2099-01-01T{k:02d}-00-00Z'; dst = os.path.join(out, rid); new.append([item, rid])
        shutil.copytree(os.path.join(root, run), dst, ignore=shutil.ignore_patterns('logcat*', 'gpufreq*', 'host_thermal*', 'background*'))
        for j in os.listdir(dst):
            f = os.path.join(dst, j, 'frames.csv')
            if not os.path.exists(f): continue
            t = j.split('-', 1)[-1]
            with open(f, newline='') as h: rd = csv.DictReader(h); cols = rd.fieldnames; rows = list(rd)
            for n, r in enumerate(rows): edit(item, t, r, n)
            with open(f, 'w', newline='') as h:
                w = csv.DictWriter(h, cols, lineterminator='\n'); w.writeheader(); w.writerows(rows)
    for item, rid in new:   # copies of the original set, for the same root
        pass
    for k, (item, run) in enumerate(d['original']):
        dst = os.path.join(out, run)
        if not os.path.exists(dst): shutil.copytree(os.path.join(root, run), dst, ignore=shutil.ignore_patterns('logcat*', 'gpufreq*', 'host_thermal*', 'background*'))
    s = os.path.join(scratch, name + '.json'); json.dump({'root': out, 'original': d['original'], 'repeat': new}, open(s, 'w'))
    return s


def run(s, *a):
    p = subprocess.run([sys.executable, 'tools/w_compare.py', 'power', s, '--set', 'both', '--unblind', 'FIXTURE', *a], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


FAILS = []


def show(name, ok):
    print('PASS' if ok else 'FAIL', name)
    if not ok: FAILS.append(name)


def mode_shift(dw): return lambda i, t, r, n: r.update(power_w=repr(float(r['power_w']) + dw)) if t not in ('PRIMER', 'S2P2-r30p60') and r['power_w'] else None


same = lambda i, t, r, n: None
CELL = lambda o: [l for l in o.splitlines() if 'original:' in l and '| repeat:' in l]
rc, o = run(make('same', same)); ok0 = rc == 0 and 'DISAGREE' not in o
show('identical copy agrees everywhere, LOW_POWER verdicts too', ok0 and 'do not agree: all launches 0, without rejected 0; LOW_POWER verdicts that differ 0' in o)
N0 = int(o.split('original: ')[1].split(' of 15')[0])
rc, o = run(make('plus', mode_shift(0.2)))
show('+0.2 W on the modes: median gap, every cell disagrees', rc == 0 and len(CELL(o)) > 0 and all('DISAGREE' in l and 'median gap 0.2' in l for l in CELL(o)))
def allp(i, t, r, n):
    if r['power_w']: r['power_w'] = repr(float(r['power_w']) + 0.2)
rc, o = run(make('common', allp)); show('a common +0.2 W cancels (paired)', rc == 0 and 'DISAGREE' not in o)
def e2(i, t, r, n):
    if i == 'W3:1' and t == 'PRIMER' and r['power_w']: r['power_w'] = repr(float(r['power_w']) + 0.6)
rc, o = run(make('e2', e2)); W3 = [l for l in CELL(o) if 'kept' in l and 'fg-async' in l and 'W3' in o[:o.index(l)].split('\nW4')[0][-3000:]]
show('E2 rejects one launch, kept n=2 in W3', rc == 0 and f'repeat: {N0 + 1} of 15' in o and 'E2' in o and 'n=2' in o.split('\nW3')[1].split('\nW4')[0])
def e1(i, t, r, n):   # distinct readings, so the burst has many samples
    if i == 'W2:1' and t == 'S2P2-r30p60-fg' and r['power_w'] and 1500 < n < 2400:
        r['power_w'] = repr(float(r['power_w']) + 1); r['battery_current_ma'] = str(900 + n // 60)
rc, o = run(make('e1', e1)); show('E1 rejects one launch, kept n=2 in W2', rc == 0 and f'repeat: {N0 + 1} of 15' in o and 'E1 S2P2-r30p60-fg' in o and 'n=2' in o.split('\nW2')[1].split('\nW3')[0])
def late(i, t, r, n):
    if i == 'W3:2' and t.endswith('-fg-async') and n % 33 == 0: r['long_frame'] = '1'
rc, o = run(make('late', late)); w3 = o.split('\nW3')[1].split('\nW4')[0]; a = w3.index('-fg-async'); blk = w3[a:]
show('W3 fg-async: repeat NOT usable, verdict DISAGREE', rc == 0 and 'repeat   late max' in blk and 'NOT usable' in blk and 'verdict: DISAGREE' in blk and 'verdicts that differ 1' in o)
# disjoint ranges but median gap under 0.10 W; sign rules through agree()
sys.path.insert(0, 'tools'); import w_compare as w
S = lambda lo, me, hi: {'n': 3, 'min': lo, 'med': me, 'max': hi}
show('disjoint ranges', w.agree(S(.10, .11, .12), S(.13, .14, .15)) == (False, ['ranges do not overlap']))
show('sign mismatch outside 0.06', 'medians differ in sign' in w.agree(S(-.09, -.07, .20), S(-.09, .02, .20))[1])
show('opposite signs inside 0.06 skip the test', w.agree(S(-.06, -.05, .05), S(-.06, .04, .05))[0])
show('0.10 W gap is not agreement', not w.agree(S(0, .10, .3), S(0, .20, .3))[0])
show('zero median symmetric', w.agree(S(-.1, 0., .2), S(-.1, .07, .2))[1] == w.agree(S(-.2, 0., .1), S(-.2, -.07, .1))[1])
def noctl(i, t, r, n): pass
s = make('noctl', noctl); fx = json.load(open(s)); rdir = os.path.join(fx['root'], fx['repeat'][0][1])
for j in os.listdir(rdir):
    if j.endswith('-S2P2-r30p60') and os.path.isdir(os.path.join(rdir, j)): shutil.rmtree(os.path.join(rdir, j))
rc, o = run(s); show('a launch without its control stops the run', rc != 0 and 'differ from its suite' in o)
s = make('chg', same); fx = json.load(open(s)); rdir = os.path.join(fx['root'], fx['repeat'][0][1]); m = json.load(open(os.path.join(rdir, 'run.json'))); m['fgPreference'] = 'lowpower'; json.dump(m, open(os.path.join(rdir, 'run.json'), 'w'))
rc, o = run(s); show('other launch arguments stop the run', rc != 0 and 'CONFIG DIFFERS' in o)
p = subprocess.run([sys.executable, 'tools/w_compare.py', 'power', sets, '--set', 'both'], capture_output=True, text=True); show('unblind guard', p.returncode != 0 and 'REFUSED' in p.stderr)
p = subprocess.run([sys.executable, 'tools/w_compare.py', 'power', s, '--set', 'repeat', '--unblind', '  '], capture_output=True, text=True); show('blank unblind text is refused', p.returncode != 0 and 'REFUSED' in p.stderr)
p = subprocess.run([sys.executable, 'tools/w_compare.py', 'idle', sets], capture_output=True, text=True); show('idle table: 30 rows', p.returncode == 0 and len(p.stdout.strip().splitlines()) == 31)
print(f'{len(FAILS)} failed'); sys.exit(1 if FAILS else 0)
