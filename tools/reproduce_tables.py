#!/usr/bin/env python3
"""Rebuild the study's result tables from the data released with this code. Python 3.8+, standard library only.

  python3 tools/reproduce_tables.py                 every table
  python3 tools/reproduce_tables.py III S14         only these tables
  python3 tools/reproduce_tables.py --list          table names, and what cannot be rebuilt
  python3 tools/reproduce_tables.py --data DIR      another data folder (default: data/ beside tools/)

Input: data/jobs.csv (one row per benchmark job; columns in data/README.md), data/quality/table8_pilot_sums.json and
data/analysis/f17_ssim.json. Ranges are over repeated launches. Exit code: 0 all tables asked for were rebuilt, 1 a file
or a job is missing (the message names it), 2 wrong usage.

Notation: a–b range over launches; late = intervals longer than 1.5 present periods; [x] = simulation speed, shown below 0.99."""
import argparse, csv, json, math, os, statistics, sys

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')
TEXT = {'run_id', 'job', 'platform', 'device', 'soc', 'os', 'build', 'status', 'reason', 'reported', 'tables', 'content', 'motion', 'effects', 'k_schedule', 'mode',
        'generator', 'pipeline', 'variant', 'nnapi_preference', 'coreml_units', 'power_source', 'idle_check', 'late_signal', 'burst_units', 'launch_burst_rule', 'event_hash'}
POCO, IP12, IP15, IP17 = 'POCO X6 Pro', 'iPhone 12', 'iPhone 15 Pro', 'iPhone 17 Pro Max'
JOBS, USED, NOTES, NOW = [], {}, {}, None


class Missing(Exception): pass


def load():
    path = os.path.join(DATA, 'jobs.csv')
    if not os.path.isfile(path): raise Missing(f'{path} not found')
    with open(path, newline='', encoding='utf-8') as f: rows = list(csv.DictReader(f))
    if not rows: raise Missing(f'{path} is empty')
    for r in rows:
        for c in r:
            if c not in TEXT: r[c] = float(r[c]) if r[c] != '' else None
    JOBS[:] = rows


def read_json(rel):
    path = os.path.join(DATA, rel)
    if not os.path.isfile(path): raise Missing(f'{path} not found')
    with open(path, encoding='utf-8') as f: return json.load(f)


def pick(runs, **cond):
    """The jobs of these launches that meet every condition: exactly one per launch, else the table is refused."""
    runs = runs.split() if isinstance(runs, str) else list(runs)
    cond.setdefault('variant', '')
    out = [r for r in JOBS if r['run_id'] in runs and r['status'] == 'ok' and all(r[c] == v for c, v in cond.items())]
    if sorted(r['run_id'] for r in out) != sorted(runs):
        raise Missing(f"data/jobs.csv: {len(out)} jobs instead of {len(runs)} for {', '.join(runs[:3])}{' ...' if len(runs) > 3 else ''} with {cond}")
    out.sort(key=lambda r: runs.index(r['run_id']))
    for r in out: USED.setdefault((r['run_id'], r['job']), set()).add(NOW)
    return out


def native(runs, **c): return pick(runs, mode='native', **c)
def fg(runs, pipe, gen='fusion', **c): return pick(runs, mode='fg', generator=gen, pipeline=pipe, **c)


def num(x, nd=1, sign=False):
    if x is None: raise Missing('data/jobs.csv: empty value in a cell that a table needs')
    return (f'{x:+.{nd}f}' if sign else f'{x:.{nd}f}').replace('-', '−')


def rng(v, nd=1, sign=False):
    """a or a–b; rounded first, as printed."""
    if not v or any(x is None for x in v): raise Missing('data/jobs.csv: empty value in a cell that a table needs')
    a, b = num(min(v), nd, sign), num(max(v), nd, sign)
    return a if a == b else f'{a}–{b}'


def col(rows, c, nd=1): return rng([r[c] for r in rows], nd)


def late_pct(rows, nd=None):
    v = [100 * r['late_count'] / r['late_n'] for r in rows]
    nd = nd or (2 if min(v) < 1 and max(v) < 10 else 1)
    def f(x): return '0' if x == 0 else '100' if round(x, 1) == 100 else f'{x:.{nd}f}'
    return f(min(v)) if f(min(v)) == f(max(v)) else f'{f(min(v))}–{f(max(v))}'


def speed(rows, limit=0.99): return f" [{col(rows, 'sim_speed', 2)}]" if min(r['sim_speed'] for r in rows) < limit else ''
def count(rows, c='late_count'): return rng([r[c] for r in rows], 0)
def note(text): NOTES.setdefault(NOW, []).append(text)


# ---------------------------------------------------------------- cost per frame pair
P1203 = '2026-12-03T02-48-34Z 2026-12-03T02-59-36Z 2026-12-03T03-10-28Z'
P1125C = '2026-11-25T03-21-15Z 2026-11-25T03-26-49Z 2026-11-25T03-32-30Z'
A14PAIR = '2026-10-05T02-47-35 2026-10-05T02-52-19 2026-10-05T02-57-03'
A17PAIR = '2026-11-13T07-19-54 2026-11-13T07-23-34 2026-11-13T07-27-11'
A19PAIR = '2026-10-07T16-47-09 2026-10-07T16-50-48 2026-10-07T16-54-26'
A14PRE = '2026-09-10T01-25-47 2026-09-10T01-34-55 2026-09-10T01-44-01'
A19PRE = '2026-10-07T16-09-26 2026-10-07T16-18-33 2026-10-07T16-27-38'
A14SWEEP = '2026-10-20T14-22-59'


def t2():
    head = ['Device, state', 'Scene', '2 × native GPU ms', 'SERIAL late / GPU / NPU', 'ASYNC late / GPU / NPU']; rows = []
    for name, runs, e, nat, ndg, ndn in ((f'{IP12} (A14)', A14PAIR, 'E0', A14PRE, 2, 1), (f'{IP12} (A14)', A14PAIR, 'E3', A14SWEEP, 2, 1), (f'{IP15} (A17 Pro)', A17PAIR, 'E0', None, 2, 1),
                                         (f'{IP17} (A19 Pro)', A19PAIR, 'E0', A19PRE, 2, 2), (f'{POCO}, 2026-12-03, battery', P1203, 'E0', P1203, 1, 1),
                                         (f'{POCO}, 2026-12-03, battery', P1203, 'E3', P1203, 1, 1), (f'{POCO}, 2026-11-25, charger', P1125C, 'E3', None, 1, 1)):
        sel = dict(effects=e, render_h=1280)
        n = rng([2 * r['gpu_frame_p50_ms'] for r in native(nat, content='S2P2', motion='MEDIUM', **sel)]) if nat else '—'
        cells = []
        for p in ('SERIAL', 'ASYNC'):
            f = fg(runs, p, **sel); cells.append(f"{count(f)}{speed(f)} / {col(f, 'gpu_pair_p50_ms', ndg)} / {col(f, 'npu_p50_ms', ndn)}")
        rows.append([name, e, n] + cells)
    note('Late = intervals of about 3600 per job. The native iPhone frames come from other launches of the app, the POCO ones from the same launches.')
    return head, rows


B1125 = '2026-11-25T07-55-37Z 2026-11-25T08-18-08Z 2026-11-25T08-40-09Z'
B1129 = '2026-11-29T09-48-14Z 2026-11-29T09-54-56Z 2026-11-29T10-01-52Z'
B1201 = '2026-12-01T06-59-07Z 2026-12-01T07-02-50Z 2026-12-01T07-06-31Z 2026-12-01T07-10-26Z 2026-12-01T07-14-08Z 2026-12-01T07-17-57Z'
B1203 = '2026-12-03T04-56-25Z 2026-12-03T05-10-16Z 2026-12-03T05-22-52Z'
B1205 = '2026-12-05T14-03-41Z 2026-12-05T14-07-21Z 2026-12-05T14-15-47Z'
PIPE = {'S': 'SERIAL', 'A': 'ASYNC', 'B': 'ASYNC2'}


def energy(rows):
    keep = [r['energy_rule_mj'] for r in rows if r['energy_rule_mj'] is not None]; out = [r['energy_mj'] for r in rows if r['energy_rule_mj'] is None]
    return rng(keep) + (f" (n = {len(keep)}; {', '.join(num(x) for x in out)} excluded by the burst rule)" if out else '')


def t3():
    head = ['k', 'Date', 'GPU clock p50 MHz', 'Battery °C', 'native 60', 'FG SERIAL', 'FG ASYNC', 'FG ASYNC2', 'mJ per frame, native; ASYNC2']; rows = []
    for k, day, runs, modes, mj in ((64, '11-25', B1125, 'NSAB', 0), (128, '11-25', B1125, 'NSAB', 0), (192, '11-25', B1125, 'NB', 1), (192, '11-29', B1129, 'NB', 1), (192, '12-01', B1201, 'NB', 1),
                                    (192, '12-05', B1205, 'NB', 0), (192, '12-03', B1203, 'S', 0), (256, '11-25', B1125, 'NSAB', 1), (256, '11-29', B1129, 'NB', 1), (512, '12-03', B1203, 'NSAB', 0)):
        g = {m: native(runs, k=k, effects='E4') if m == 'N' else fg(runs, PIPE[m], k=k, effects='E4') for m in modes}
        def cell(m): return f"{col(g[m], 'gpu_pair_p50_ms')} · {late_pct(g[m])}{speed(g[m])}" if m in g else '—'
        every = [r for v in g.values() for r in v]; clk = {m: col(v, 'gpu_clock_p50_mhz', 0) for m, v in g.items()}
        base = max(clk.values(), key=list(clk.values()).count)
        clock = ', '.join([base] + [f"{PIPE.get(m, 'native')} {c}" for m, c in clk.items() if c != base])
        batt = f"{num(min(r['battery_temp_start_c'] for r in every))}–{num(max(r['battery_temp_max_c'] for r in every))}"
        rows.append([str(k), f'{day} (×{len(runs.split())})', clock, batt] + [cell(m) for m in 'NSAB'] + [f"{energy(g['N'])}; {energy(g['B'])}" if mj else '—'])
    note('POCO X6 Pro on battery. GPU p50 ms per frame (native) or per pair (FG) · late % [sim speed]. On time = late ≤ 1 % and sim speed ≥ 0.99.')
    note('The clock is the time-weighted median per job; the shares at 740, 601 and 265 MHz and the ceiling are columns of data/jobs.csv.')
    note('k = 512: one native launch reads 265 MHz for 84 % of the job with a single clock event and an unchanged GPU time, so that reading is a trace artefact.')
    note('Energy of the other rows is in data/jobs.csv and is not part of this table.')
    return head, rows


# ---------------------------------------------------------------- power per mode
def power_set(which):
    lo, hi = {'first': ('2026-12-03T03-21-37Z', '2026-12-03T04-27-55Z'), 'repeat': ('2026-12-03T07-22-03Z', '2026-12-03T08-26-12Z')}[which]
    runs = sorted({r['run_id'] for r in JOBS if lo <= r['run_id'] <= hi})
    if len(runs) != 15: raise Missing(f'data/jobs.csv: {len(runs)} launches instead of 15 in the {which} power set')
    return runs


BLEND = dict(generator='blend', variant='')
MODES = {  # label: conditions of the frame-generation job
    'Copies only, SUSTAINED': dict(BLEND, pipeline='SERIAL', nnapi_preference='SUSTAINED_SPEED', variant='copies-only'),
    'Blend SERIAL, SUSTAINED (default)': dict(BLEND, pipeline='SERIAL', nnapi_preference='SUSTAINED_SPEED', nnapi_burst=1),
    'Blend ASYNC, SUSTAINED': dict(BLEND, pipeline='ASYNC', nnapi_preference='SUSTAINED_SPEED', nnapi_burst=1),
    'FUSION SERIAL, SUSTAINED': dict(BLEND, generator='fusion', pipeline='SERIAL', nnapi_preference='SUSTAINED_SPEED', nnapi_burst=1),
    'Blend SERIAL, LOW_POWER': dict(BLEND, pipeline='SERIAL', nnapi_preference='LOW_POWER', nnapi_burst=1),
    'Blend ASYNC, LOW_POWER': dict(BLEND, pipeline='ASYNC', nnapi_preference='LOW_POWER', nnapi_burst=1),
    'Blend SERIAL, FAST_SINGLE_ANSWER': dict(BLEND, pipeline='SERIAL', nnapi_preference='FAST_SINGLE_ANSWER', nnapi_burst=1),
    'Blend SERIAL, SUSTAINED, burst off': dict(BLEND, pipeline='SERIAL', nnapi_preference='SUSTAINED_SPEED', nnapi_burst=0)}


def paired(which, label):
    """(mode jobs, re-present controls of the same launches), three each."""
    cond = MODES[label]
    runs = [r for r in power_set(which) if any(j['run_id'] == r and j['mode'] == 'fg' and all(j[c] == v for c, v in cond.items()) for j in JOBS)]
    if len(runs) != 3: raise Missing(f'data/jobs.csv: {len(runs)} launches instead of 3 for {label}, {which} power set')
    return pick(runs, mode='fg', **cond), pick(runs, mode='repeat')


def med(v, nd, sign=False): return f'{num(statistics.median(v), nd, sign)} [{num(min(v), nd, sign)}, {num(max(v), nd, sign)}]'


def added(which, label):
    m, c = paired(which, label)
    if any(r['power_w'] is None for r in m + c): raise Missing(f'data/jobs.csv: no power for {label}, {which} power set')
    return [a['power_w'] - b['power_w'] for a, b in zip(m, c)]


def t4():
    head = ['Mode', 'Mode W, median [min, max]', 'Mode − control W, median [min, max]', 'Late intervals per launch']; rows = []
    for name, lab, nd in (('Copies only (hand-off, no NPU operation)', 'Copies only, SUSTAINED', 3), ('Blend (two fp16 operations)', 'Blend SERIAL, SUSTAINED (default)', 3), ('FUSION (3.36 GMAC core)', 'FUSION SERIAL, SUSTAINED', 2)):
        m, _ = paired('first', lab); late = [f"{r['late_count']:.0f}" for r in sorted(m, key=lambda r: r['late_count'])]
        rows.append([name, med([r['power_w'] for r in m], nd), med(added('first', lab), 3 if lab.startswith('Copies') else 2, True), late[0] if len(set(late)) == 1 else ', '.join(late)])
    note('POCO X6 Pro on battery, 30 → 60 Hz, 720p, first set of 2026-12-03; control = re-present job of the same launch.')
    return head, rows


def t13():
    head = ['Mode, preference', 'NPU p50 ms (repeat)', 'First set, W', 'Repeat set, W', 'Agreement']; rows = []
    for lab in MODES:
        a, b = added('first', lab), added('repeat', lab); ma, mb = statistics.median(a), statistics.median(b)
        ok = max(min(a), min(b)) <= min(max(a), max(b)) and abs(ma - mb) < .10 and (max(abs(ma), abs(mb)) <= .06 or (ma > 0) == (mb > 0))
        verdict = 'agree' if ok else f'disagree ({num(abs(ma - mb), 2)} W)'
        jobs = [paired(s, lab)[0] for s in ('first', 'repeat')]
        if 'LOW_POWER' in lab:
            on = [all(100 * r['late_count'] / r['late_n'] <= 1 and r['sim_speed'] >= .99 for r in s) for s in jobs]
            verdict += '; on-time verdict ' + ('same' if on[0] == on[1] else 'differs')
        npu = '—' if lab.startswith('Copies') else f"{col(jobs[0], 'npu_p50_ms')} ({col(jobs[1], 'npu_p50_ms')})"
        rows.append([lab, npu, med(a, 3, True), med(b, 3, True), verdict])
    note('Mode − control, median [min, max]. Agree = ranges overlap, medians differ by under 0.10 W and have the same sign (docs/ks/PREREG_W_REPEAT_20261203.md).')
    return head, rows


def t14():
    head = ['Preference', 'Pipeline', 'W, first; repeat', 'Late %, first; repeat', 'mJ per submitted frame, first; repeat']; rows = []
    for pref in ('LOW_POWER', 'SUSTAINED'):
        lab = {p: next(m for m in MODES if m.startswith(f'Blend {p}, {pref}')) for p in ('SERIAL', 'ASYNC')}
        for p in ('ASYNC', 'SERIAL', 'control'):
            s = [paired(w, lab['ASYNC'])[1] if p == 'control' else paired(w, lab[p])[0] for w in ('first', 'repeat')]
            rows.append([pref, p, '; '.join(col(x, 'power_w', 2) for x in s), '; '.join(late_pct(x, 2) for x in s), '; '.join(col(x, 'energy_mj') for x in s)])
    return head, rows


# ---------------------------------------------------------------- quality by region
def t5():
    sums, ssim = read_json('quality/table8_pilot_sums.json'), read_json('analysis/f17_ssim.json')
    preds = (('model', 'Model'), ('mv_warp_blend', 'Warp'), ('blend', 'Blend'), ('repeat', 'Repeat')); rows = []; q = list(sums['sequences'].values())
    for i, reg in enumerate(('whole', 'particle', 'solid', 'born', 'dying')):
        psnr = [num(-10 * math.log10(sum(s['se_sum'][p][i] for s in q) / sum(s['px'][i] for s in q))) for p, _ in preds]
        rows.append([reg if i else 'whole frame'] + psnr + [num(ssim['ssim'][p][reg], 3) for p, _ in preds[:2]])
    note(f"{sum(s['triplets'] for s in q)} test triplets. PSNR is recomputed from the released squared-error sums and pixel counts; SSIM is the released pooled value.")
    note('Going back to the frames needs the captures and region masks, which are not released.')
    return ['Region'] + [f'{n} dB' for _, n in preds] + ['Model SSIM', 'Warp SSIM'], rows


# ---------------------------------------------------------------- render-cost sweeps
def lsp(rows):
    v = [100 * r['late_count'] / r['late_n'] for r in rows]
    def f(x): return '100' if round(x, 1) == 100 else num(x)
    return f"{f(min(v)) if f(min(v)) == f(max(v)) else f(min(v)) + '–' + f(max(v))} %, {col(rows, 'sim_speed', 2)}"


def level(k): return dict(k=k, effects='E4' if k else 'E3', render_h=1280)


def s3():
    head = ['Device (power)', 'k', 'native 60: GPU ms, late, speed', 'FUSION SERIAL: GPU + NPU ms, late, speed', 'GPU clock p50 MHz, native / FG (FG share at 265 MHz)']; rows = []
    for name, run, ks in (('POCO (battery)', '2026-10-18T17-15-01Z', (0, 64, 128, 256, 512)), ('iPhone 12 (battery)', A14SWEEP, (0, 64, 128, 256, 512)), ('iPhone 17 Pro Max (charger)', '2026-10-18T17-11-22', (256, 512))):
        for k in ks:
            n, f = native(run, **level(k)), fg(run, 'SERIAL', **level(k))
            clock = f"{num(n[0]['gpu_clock_p50_mhz'], 0)} / {num(f[0]['gpu_clock_p50_mhz'], 0)} ({num(f[0]['clock_265_pct'], 0)} %)" if name.startswith('POCO') else '—'
            rows.append([name, str(k), f"{col(n, 'gpu_frame_p50_ms')}, {lsp(n)}", f"{col(f, 'gpu_frame_p50_ms')} + {col(f, 'npu_p50_ms')}, {lsp(f)}", clock])
    note('GPU = the draw that renders the frame. One launch per device.')
    return head, rows


def s4():
    head = ['Device (GPU)', 'S0P0', 'S1P1', 'S2P2', 'S3P3', 'S2P4', 'launches']; rows = []
    for name, runs in (('iPhone 12 (A14), 09-10, unplugged', A14PRE), ('iPhone 12 (A14), 09-21, charger', '2026-09-21T04-45-08 2026-09-21T04-54-14 2026-09-21T05-03-21'), ('iPhone 17 Pro Max (A19 Pro)', A19PRE),
                       ('POCO X6 Pro (Mali-G615)', '2026-10-28T08-52-26Z 2026-10-28T08-58-13Z 2026-10-28T09-04-01Z'), ('Galaxy Tab S7+ (Adreno 650)', '2026-10-16T01-14-53Z'),
                       ('Galaxy Tab S6 Lite (Mali-G72)', '2026-10-14T13-56-08Z 2026-10-14T14-05-16Z 2026-10-14T14-14-24Z')):
        cells = []
        for c in head[1:6]:
            sel, star = runs.split(), ''
            if name.startswith('POCO') and c == 'S3P3': sel, star = sel[1:], '*'
            n = native(sel, content=c, motion='MEDIUM', effects='E0')
            cells.append(num(statistics.median(r['gpu_frame_p50_ms'] for r in n), 2) if 'S6 Lite' in name else col(n, 'gpu_frame_p50_ms', 2) + star)
        rows.append([name] + cells + [str(len(runs.split()))])
    note('GPU p50 ms per rendered frame. * two launches: a call rang during the third (status "excluded" in data/jobs.csv). The Tab S6 Lite row gives the median launch.')
    return head, rows


def s5():
    a, b = '2026-10-20T12-57-28Z', '2026-10-20T13-43-19Z'; rows = []
    for k in (0, 64, 128, 256, 512):
        n = native(f'{a} {b}' if k >= 256 else a, present_hz=60, **level(k))
        rows.append([str(k), f"{num(statistics.fmean(r['gpu_frame_p50_ms'] for r in n))}, {lsp(n)}" + (' (n = 2)' if len(n) == 2 else ''), num(statistics.fmean(r['gpu_clock_p50_mhz'] for r in n), 0)])
    note('Galaxy Z Fold 8 on battery. With two launches: mean GPU time and clock, range of late share and speed.')
    return ['k', 'native 60: GPU ms, late, speed', 'GPU clock p50 MHz'], rows


def s6():
    where = {'POCO': {k: '2026-10-17T13-47-51Z' for k in (0, 16, 32, 64, 128)},
             IP12: {**{k: '2026-10-17T22-46-39' for k in (0, 16, 32)}, **{k: '2026-10-17T22-51-42' for k in (48, 64, 128)}},
             IP17: {32: '2026-10-17T22-22-15', 64: '2026-10-17T22-25-03', 128: '2026-10-17T22-22-15'}}; rows = []
    for k in (0, 16, 32, 48, 64, 128):
        cells = []
        for d, at in where.items():
            if k not in at: cells.append('—'); continue
            n = [r for r in native(at[k], k=k, effects='E4' if k else 'E3')]
            if n[0]['render_h'] <= 1280: raise Missing(f'data/jobs.csv: {d}, k = {k} is not a panel-resolution job')
            cells.append(f"{col(n, 'gpu_frame_p50_ms', 2)} / {count(n)}")
        rows.append([str(k)] + cells)
    note('Rendered at the panel resolution. Cells: GPU p50 ms / late intervals of about 3600.')
    return ['k', 'POCO (Mali-G615)', 'iPhone 12 (A14)', 'iPhone 17 Pro Max (A19 Pro)'], rows


def full(rows, clock=True):
    c = col(rows, 'gpu_pair_p50_ms') + (f" + {col(rows, 'npu_p50_ms')}" if rows[0]['mode'] == 'fg' else '')
    return f"{c}, {lsp(rows)}" + (f", {col(rows, 'gpu_clock_p50_mhz', 0)}" if clock else '')


def s7():
    a, b = '2026-10-21T08-42-33Z', '2026-10-20T06-30-18Z'
    rows = [[str(k), full(native(a, k=k)), full(fg(a, 'SERIAL', k=k)), full(fg(b, 'ASYNC', k=k)), full(fg(b, 'ASYNC2', k=k)), full(pick(b, mode='repeat', variant='model-loaded', k=k))] for k in (64, 128, 256)]
    note('POCO on the charger, one launch per cell. Cells: GPU per pair (+ NPU) ms, late, speed, GPU clock p50 MHz.')
    return ['k', 'native 60', 'FG SERIAL', 'FG ASYNC', 'FG ASYNC2', 're-present, network loaded'], rows


def s8():
    pre = '2026-10-25T08-00-43Z 2026-10-25T08-04-03Z 2026-10-25T08-07-23Z'; rows = []
    for k, name, runs, modes in ((192, 'charger, 10-25', '2026-10-25T08-10-55Z', 'NSB'), (256, 'charger, 10-25', pre, 'NB'), (128, 'battery, 11-25', B1125, 'NSB'), (192, 'battery, 11-25', B1125, 'NB'), (256, 'battery, 11-25', B1125, 'NSB'),
                                 (192, 'battery, 11-29', B1129, 'NB'), (256, 'battery, 11-29', B1129, 'NB'), (192, 'battery, 12-01', B1201, 'NB')):
        def cell(m):
            if m not in modes: return '—'
            r = native(runs, k=k) if m == 'N' else fg(runs, PIPE[m], k=k)
            npu = f" + {col(r, 'npu_p50_ms')}" if m != 'N' else ''
            return f"{col(r, 'gpu_pair_p50_ms')}{npu}, {late_pct(r) if name.startswith('battery') else col(r, 'late_pct')} %, {col(r, 'sim_speed', 2)}"
        rows.append([str(k), name] + [cell(m) for m in 'NSB'])
    note('POCO. Cells: GPU per pair (+ NPU) ms, late, speed; ranges over the launches.')
    return ['k', 'State', 'native 60', 'FG SERIAL', 'FG ASYNC2'], rows


def s9():
    rows = [[str(k), lsp(native(A14SWEEP, **level(k)))] + [full(fg(A14SWEEP if p == 'SERIAL' else '2026-10-21T06-40-52', p, k=k), clock=False) for p in PIPE.values()] for k in (64, 128, 256)]
    note('iPhone 12 on battery, one launch per cell. Cells: GPU per pair + NPU ms, late, speed; late = intervals between display timestamps.')
    return ['k', 'native 60: late, speed', 'FG SERIAL', 'FG ASYNC', 'FG ASYNC2'], rows


# ---------------------------------------------------------------- 60 -> 120 Hz and MetalFX
A19FAST = '2026-10-07T16-37-12 2026-10-07T16-40-19 2026-10-07T16-43-25'
A17FAST = '2026-11-13T07-10-12 2026-11-13T07-13-23 2026-11-13T07-16-32'
TABFAST = '2026-10-07T16-54-14Z 2026-10-07T16-57-04Z 2026-10-07T16-59-53Z'


def each(rows, c, nd): return ' / '.join(num(r[c], nd) for r in rows)


def s10():
    rows = []
    def add(dev, mode, r, npu=False):
        ios = r[0]['late_signal'] == 'presented'
        def cell(c, nd): return each(r, c, nd) if mode == 'MetalFX' else col(r, c, nd)
        rows.append([dev, mode, cell('presented_mean_ms' if ios else 'callback_mean_ms', 2), cell('interval_p99_ms', 2), cell('callback_p99_ms', 2), cell('long_callbacks', 0), cell('late_count', 0) if ios else '—',
                     cell('gpu_pair_p50_ms', 2), col(r, 'npu_p50_ms', 2) if npu else '—'])
    for dev, runs in ((IP17, A19FAST), (IP15, A17FAST)):
        c = dict(effects='E0', present_hz=120)
        add(dev, 'native 120', native(runs, **c)); add(dev, 're-present 60 → 120', pick(runs, mode='repeat', **c))
        for p in ('SERIAL', 'ASYNC'): add(dev, f'FUSION {p}', fg(runs, p, **c), True)
        add(dev, 'MetalFX', pick(runs, mode='fg', generator='metalfx', **c))
        if dev == IP17:
            for e, r in (('E2', '2026-10-17T06-10-42'), ('E3', '2026-10-17T06-06-28')):
                add(dev, f'native 120, {e} (×1)', native(r, effects=e, present_hz=120)); add(dev, f'FUSION SERIAL, {e} (×1)', fg(r, 'SERIAL', effects=e, present_hz=120), True)
    tab = [r for e in ('E0', 'E1', 'E2', 'E3') for r in native(TABFAST, effects=e, present_hz=120)]; add('Galaxy Tab S7+', 'native 120, E0–E3', tab)
    add('Galaxy Tab S7+', 're-present 60 → 120', pick(TABFAST, mode='repeat', present_hz=120))
    note('Intervals: display timestamps on the iPhones, frame-loop callbacks on the tablet. GPU p50 per rendered frame (native) or per pair. MetalFX: one value per launch.')
    note(f"GPU clock p50 of the tablet's native jobs: {col(tab, 'gpu_clock_p50_mhz', 0)} MHz.")
    return ['Device', 'Mode', 'Interval mean ms', 'Interval p99 ms', 'Callback p99 ms', 'Long callbacks', 'True drops', 'GPU ms', 'NPU ms'], rows


def s12():
    rows = []
    def add(name, runs, fusion=True, **c):
        m = pick(runs, mode='fg', generator='metalfx', **c); f = fg(runs, 'SERIAL', **c) if fusion else None
        rest = ' / '.join(num(r['gpu_pair_p50_ms'] - r['gpu_frame_p50_ms'], 1) for r in m)
        rows.append([name, each(m, 'gpu_pair_p50_ms', 2), f"{each(m, 'gpu_frame_p50_ms', 1)} + {rest}", each(m, 'late_count', 0)] + ([each(f, 'gpu_pair_p50_ms', 2), each(f, 'gpu_frame_p50_ms', 1), each(f, 'npu_p50_ms', 2),
                    each(f, 'late_count', 0), ' / '.join(num(x['gpu_pair_p50_ms'] / y['gpu_pair_p50_ms'], 2) for x, y in zip(m, f))] if f else ['—'] * 5))
    for e in ('E0', 'E1', 'E2', 'E3'): add(f'{IP12}, 720p {e}, HDR colour', '2026-10-02T07-34-47', effects=e, render_h=1280)
    for e in ('E0', 'E3'): add(f'{IP12}, 720p {e}, 8-bit colour', '2026-10-02T08-13-15', fusion=False, effects=e, render_h=1280)
    add(f'{IP12}, 720p E3, 8-bit colour, profiled', '2026-10-02T08-19-25', effects='E3', render_h=1280, variant='profiled')
    for e in ('E0', 'E1', 'E2', 'E3'): add(f'{IP12}, panel resolution, {e}', '2026-10-02T07-49-49', effects=e)
    add(f'{IP17}, 720p E0', A19PAIR, effects='E0'); add(f'{IP15}, 720p E0', A17PAIR, effects='E0')
    add(f'{IP17}, 720p E0, 60 → 120 Hz', A19FAST, effects='E0', present_hz=120)
    note('GPU p50 ms per pair, one value per launch in time order; late = intervals between display timestamps. The last column divides the two GPU medians of the same launch.')
    note('Not rebuilt: the per-pass GPU spans.')
    return ['Device, job', 'MetalFX GPU', 'of it: rendered draw + re-present', 'MetalFX late', 'FUSION SERIAL GPU', 'of it: rendered draw', 'FUSION NPU', 'FUSION late', 'MetalFX / FUSION GPU'], rows


# ---------------------------------------------------------------- cost table on battery
def s16():
    rows = []
    for k in (64, 128, 192, 256):
        for m in ('N60', 'N30', 'FG-SERIAL', 'FG-ASYNC', 'FG-ASYNC2'):
            if k == 192 and m not in ('N60', 'FG-ASYNC2'): continue
            def get(runs): return native(runs, k=k) if m == 'N60' else pick(runs, mode='repeat', variant='model-loaded', k=k) if m == 'N30' else fg(runs, m[3:], k=k)
            cells = ['—'] * 8
            if k != 192:
                x = get('2026-10-24T13-22-36Z')[0]; e = x['energy_rule_mj']
                cells = [num(x['gpu_clock_ceiling_mhz'], 0), num(x['gpu_clock_p50_mhz'], 0), num(100 * x['late_count'] / x['late_n']), num(x['callback_mean_ms']), num(x['gpu_mean_ms']), num(x['gpu_frame_p50_ms'])]
                cells += ['—', '—'] if e is None else [num(x['power_rule_w'], 2), num(e)]
                if e is None: note(f"k = {k}, {m}: the burst rule drops the energy; {num(x['energy_mj'])} mJ without it.")
            q = get(B1125)
            rows.append([str(k), m] + cells + [col(q, 'late_pct') + speed(q), col(q, 'energy_rule_mj')])
    note('Left: one launch of 2026-10-24 (before the factory reset); right: three launches of 2026-11-25. N30 = half rate with each frame shown twice.')
    return ['k', 'Mode', 'Clock ceiling MHz', 'Clock p50 MHz', 'Late %', 'Interval ms', 'GPU ms/frame (mean)', 'Rendered frame p50 ms', 'P W', 'mJ/frame', 'After the reset: late %', 'After the reset: mJ/frame'], rows


TABLES = {'II': ('GPU and NPU cost of one frame pair', t2), 'III': ('Boundary cells by GPU clock state', t3), 'IV': ('Whole-device power per mode', t4), 'V': ('Quality by region', t5),
          'S3': ('Render-cost sweep, SERIAL', s3), 'S4': ('GPU time per rendered frame, no frame generation', s4), 'S5': ('Galaxy Z Fold 8, native', s5), 'S6': ('Light-loop calibration at panel resolution', s6),
          'S7': ('POCO on the charger, every mode', s7), 'S8': ('POCO boundary cells with repeats', s8), 'S9': ('iPhone 12 pipelines on battery', s9), 'S10': ('60 Hz render to 120 Hz present', s10),
          'S12': ('MetalFX against the trained network', s12), 'S13': ('Power per NNAPI preference, two sets', t13), 'S14': ('Energy per submitted frame, blend', t14), 'S16': ('Cost table on battery', s16)}
CANNOT = [('I, S1, S2', 'device, preset and driver lists; the data are in the device block of each summary.json and in core/src/config_presets.cpp'),
          ('S11', 'NPU probe on the Snapdragon tablet; raw output in results/android/npu_probe_tabs7plus_2026-10-09.json'),
          ('S15', 'policy replay; needs the per-frame session logs, which are not released. Its cost table and printed result are docs/ks/onestate_20261203/sessions5_*'),
          ('S17', 'launch ledger; build, power source, panel rate, brightness, temperatures, idle check and exclusions are columns of data/jobs.csv, the job rotation is not released'),
          ('S18', 'hypotheses; text drawn from the other tables'),
          ('S19, S20', 'quality details; released as results in data/analysis/f17_ssim.json and data/quality/diagnose_born_regen.json, the captures are not released')]


def build(names=None):
    """{table: dict(title, head, rows, notes)} and {table: message} for tables that miss data."""
    global NOW
    out, bad = {}, {}; load(); USED.clear(); NOTES.clear()
    for t in names or TABLES:
        NOW = t
        try: head, rows = TABLES[t][1](); out[t] = dict(title=TABLES[t][0], head=head, rows=rows, notes=NOTES.get(t, []))
        except Missing as e: bad[t] = str(e)
        except KeyError as e: bad[t] = f'column or key {e} is missing in the data'
    return out, bad


def jobs_used():
    """{(run, job): tables} for every job behind a printed cell."""
    _, bad = build()
    if bad: raise SystemExit('tables without data: ' + '; '.join(f'{t}: {w}' for t, w in bad.items()))
    return {k: [t for t in TABLES if t in v] for k, v in USED.items()}


def show(t, d):
    w = [max(len(r[i]) for r in [d['head']] + d['rows']) for i in range(len(d['head']))]
    def line(r): return '| ' + ' | '.join(c.ljust(n) for c, n in zip(r, w)) + ' |'
    print(f"\n## Table {t}: {d['title']}\n"); print(line(d['head'])); print('|' + '|'.join('-' * (n + 2) for n in w) + '|')
    for r in d['rows']: print(line(r))
    for n in d['notes']: print(f'\n{n}')


def main():
    global DATA
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('tables', nargs='*', metavar='TABLE'); ap.add_argument('--data', default=DATA); ap.add_argument('--list', action='store_true'); a = ap.parse_args()
    DATA = a.data; unknown = [t for t in a.tables if t not in TABLES]
    if unknown: ap.error(f"cannot rebuild {', '.join(unknown)}; known: {', '.join(TABLES)}")
    out = bad = {}
    if a.list:
        for t, v in TABLES.items(): print(f'{t:<5}{v[0]}')
    else:
        try: out, bad = build(a.tables)
        except Missing as e: print(f'ERROR: {e}. Nothing was rebuilt.', file=sys.stderr); return 1
        for t, d in out.items(): show(t, d)
    if not a.tables:
        print('\n## Not rebuilt from the released data\n')
        for t, why in CANNOT: print(f'- {t}: {why}.')
    if a.list: return 0
    print(f'\n{len(out)} of {len(out) + len(bad)} tables rebuilt.', flush=True)
    for t, why in bad.items(): print(f'ERROR: Table {t} not rebuilt: {why}', file=sys.stderr)
    return 1 if bad else 0


if __name__ == '__main__': sys.exit(main())
