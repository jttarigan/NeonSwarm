#!/usr/bin/env python3
"""§7 offline policy evaluation: a per-mode cost table from measured jobs, then policies replayed over session traces.

  table   tools/policy_replay.py table <result roots or run/job dirs ...> [-o table.json] [--thermal] [--settle 1.0]
                                 [--render 720x1280] [--power unplugged|charging|any] [--test <regex on testId>]
  replay  tools/policy_replay.py replay table.json <trace job dirs ...> [--window 1] [--late-max 0.01] [--lmax 1,2,3]
                                 [--delta 0.1] [--hysteresis 2] [--allow-n30] [--validate]

Modes (the study text (s7, not released) §7.1): N60 = native at the display rate, N30 = native at half rate + re-present, and
FG-<pipeline>[-LP] = 30 -> 60 frame generation (SERIAL / ASYNC / ASYNC2; -LP = NNAPI PREFER_LOW_POWER). A job gives
its mode from its config (frameGenMode, render/present rates, the backend's preference), or per frame from the
frames.csv `mode` column when it ran under a modeSchedule (FG there = the job's own FG mode). A frame-generation
job that generated nothing (backend unavailable) is a re-present control, not FG, and is skipped with a warning.

Cost table cells are keyed by (device, mode, light_loop) — plus thermal_state with --thermal — and hold, over the
measure-phase frames of every job that passes the filters (--render = the job's render size, --power = its
stateStart.batteryState, --test = a regex on its testId; a table that mixes resolutions, presets or power states
is not a cost table, so pass the §5.3 sweep jobs of one state), over the
measure-phase frames of every job given: frames, late fraction (iOS: presented_interval_ms > 1.5 periods = true
drops; Android: long_frame, the frame-loop interval > 1.5 periods), GPU ms per presented frame (mean = the policy's
cost; p50 over all presented frames, and over rendered frames only = the render frame §5.3 quotes), the mean frame
interval, and on Android the whole-device power (time integral of the logged power, sample and hold; the old mean of the
distinct battery readings is kept as powerWUnique for sensitivity, see class Cell)
and mJ per presented frame = P x mean interval. Pass only launches the frozen energy rule accepts when energy
matters; launches marked `rejected` in run.json are skipped here. Frames within --settle s after a scheduled mode
switch are left out of the cells and measured as the switch cost instead (extra late frames per switch).

Added latency in present periods (§3.4): N60 0, N30 1, SERIAL 1, ASYNC 2, ASYNC2 3.

replay windows each trace by --window s of simulation time (content level = the window's most common light_loop,
thermal = its highest thermal_state), then runs every fixed mode, the hindsight oracle (dynamic programming with
switch costs; it minimises energy when every cell of the device has power, else GPU ms), the threshold policy (FG when N60's GPU ms > (1 - delta) x period, shallowest pipeline that meets
the late limit and runs at speed >= 0.99, hysteresis of h windows) and, where power exists, the energy-aware threshold policy (the lowest-mJ
FG mode that meets the limits). A window whose cell is missing makes that mode unavailable there; the counts are
printed. N30 shows each rendered frame twice (30 distinct frames/s), so it is reported as a fixed baseline but is no
choice for the oracle or the policies unless --allow-n30. --validate replays each trace's own fixed mode and prints it next to the trace's measured values (§7.5 (1)).
Std-lib only."""
import argparse, csv, json, os, re, statistics, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from energy_rule import tripped_frames
from collections import Counter, defaultdict

LATENCY = {'N60': 0, 'N30': 1, 'SERIAL': 1, 'ASYNC': 2, 'ASYNC2': 3}


def latency(mode):
    return LATENCY['N60'] if mode == 'N60' else LATENCY['N30'] if mode == 'N30' else LATENCY[mode.split('-')[1]]


def num(s, default=None):
    try:
        return float(s) if s not in ('', None) else default
    except ValueError:
        return default


def job_dirs(paths):
    """Every job dir (with frames.csv + summary.json) under the given roots, run dirs or job dirs."""
    out = []
    for p in paths:
        for root, dirs, files in os.walk(p):
            if 'frames.csv' in files and 'summary.json' in files:
                out.append(root)
                dirs[:] = []
            dirs.sort()
    return sorted(out)


def load_job(d):
    with open(os.path.join(d, 'summary.json')) as f:
        summ = json.load(f)
    cfg = {}
    if os.path.exists(os.path.join(d, 'config.json')):
        with open(os.path.join(d, 'config.json')) as f:
            cfg = json.load(f)
    run = {}
    if os.path.exists(os.path.join(os.path.dirname(d), 'run.json')):
        with open(os.path.join(os.path.dirname(d), 'run.json')) as f:
            run = json.load(f)
    with open(os.path.join(d, 'frames.csv')) as f:
        rows = [r for r in csv.DictReader(f) if r.get('phase') == 'measure']
    return summ, cfg, run, rows


def device_of(summ):
    dev = summ.get('device') or {}
    if isinstance(dev, dict):
        return dev.get('model') or dev.get('modelIdentifier') or dev.get('deviceModel') or 'unknown'
    return str(dev)


def power_state(summ):
    """'unplugged' or 'charging' from the job's stateStart.batteryState (both platforms write unplugged / charging /
    full / notCharging); '' when the job has no state."""
    st = str((summ.get('stateStart') or {}).get('batteryState') or '').lower()
    return '' if not st else 'unplugged' if st in ('unplugged', 'discharging') else 'charging'


def job_mode(summ, cfg):
    """The job's configured mode name, or None for a frame-generation job that generated nothing."""
    fgm = summ.get('frameGenMode', cfg.get('frameGenMode', 'NONE'))
    render, present = int(summ.get('renderRateHz', 60)), int(summ.get('presentRateHz', 60))
    if fgm in (None, 'NONE'):
        return 'N60' if render == present else 'N30' if present == 2 * render else None
    if present != 2 * render or not (summ.get('measure') or {}).get('generatedFrames'):
        return None
    pipe = summ.get('frameGenPipeline') or 'SERIAL'
    pref = (summ.get('frameGenBackend') or {}).get('preference') or ''
    return f'FG-{pipe}' + ('-LP' if pref == 'PREFER_LOW_POWER' else '')


def late(row, period_ms):
    pres = num(row.get('presented_interval_ms'))
    if pres is not None:
        return pres > 1.5 * period_ms
    return row.get('long_frame') == '1'


class Cell:
    """Energy (AS02, DA-20261126-1, 2026-11-28): power is the time integral of the per-frame power_w column, sample and
    hold (the reading logged at frame i-1 holds until frame i), over the cell's kept intervals: P = sum(p dt) / sum(dt).
    The old estimator (mean of the distinct (current, voltage) readings) stays as powerWUnique / mJPerFrameUnique for
    the sensitivity check."""
    def __init__(self):
        self.frames = 0; self.late = 0; self.gpu = []; self.gpu_rendered = []; self.interval = []; self.interval_kept = []; self.power = []; self.jobs = set()
        self.e_j = 0.0; self.t_s = 0.0

    def add(self, row, period_ms, job, battery_seen, on_battery=True, held=None):
        """held = (power W logged at the previous frame of the same job, seconds since that frame) or None."""
        self.frames += 1; self.late += late(row, period_ms); self.jobs.add(job)
        g = num(row.get('gpu_ms'))
        if g is not None:
            self.gpu.append(g)
            if row.get('rendered') == '1': self.gpu_rendered.append(g)   # the render frame (§5.3's GPU p50)
        i = num(row.get('present_interval_ms'))
        if i: self.interval.append(i)
        if i and on_battery: self.interval_kept.append(i)   # CC-20261128-2 M6: energy per frame uses kept frames only
        cur, volt = row.get('battery_current_ma'), row.get('battery_voltage_mv')
        p = num(row.get('power_w'))
        if on_battery and p is not None and (cur, volt) not in battery_seen:   # distinct readings (old estimator, sensitivity only); a charger makes the reading meaningless
            battery_seen.add((cur, volt)); self.power.append(p)
        if on_battery and held and held[0] is not None and held[1] and held[1] > 0:
            self.e_j += held[0] * held[1]; self.t_s += held[1]

    def summary(self):
        mean_int = statistics.fmean(self.interval) if self.interval else None
        mean_kept = statistics.fmean(self.interval_kept) if self.interval_kept else None
        enough = len(self.power) >= 5   # same availability rule as before: >= 5 distinct battery readings
        pu = statistics.fmean(self.power) if enough else None
        p = self.e_j / self.t_s if enough and self.t_s > 0 else None
        return {'frames': self.frames, 'jobs': len(self.jobs), 'lateFrac': self.late / self.frames if self.frames else None,
                'gpuMsMean': statistics.fmean(self.gpu) if self.gpu else None,
                'gpuMsP50': statistics.median(self.gpu) if self.gpu else None,
                'gpuMsRenderedP50': statistics.median(self.gpu_rendered) if self.gpu_rendered else None,
                'intervalMsMean': mean_int, 'powerW': p, 'powerSamples': len(self.power), 'powerSeconds': self.t_s,
                'mJPerFrame': p * mean_kept if p is not None and mean_kept else None, 'keptFrames': len(self.interval_kept),
                'powerWUnique': pu, 'mJPerFrameUnique': pu * mean_kept if pu is not None and mean_kept else None}


def build_table(paths, thermal, settle_s, render=None, power='any', test=None, no_power=(), switch_only=()):
    cells = defaultdict(Cell)
    switch = defaultdict(lambda: {'switches': 0, 'lateFrames': 0, 'frames': 0, 'framesByK': Counter()})
    sw_steady = defaultdict(lambda: [0, 0])   # (dev, mode, k) -> [frames, late] outside the settle windows of switch series
    for d in job_dirs(paths):
        summ, cfg, run, rows = load_job(d)
        if run.get('rejected') or summ.get('testId') == 'PRIMER' or not rows:
            continue
        if render and f"{summ.get('renderWidth')}x{summ.get('renderHeight')}" != render:
            continue
        if test and not re.search(test, summ.get('testId') or cfg.get('testId') or ''):
            continue
        if power != 'any' and power_state(summ) != power:
            continue
        base = job_mode(summ, cfg)
        scheduled = any(r.get('mode') for r in rows)
        if base is None and not scheduled:
            print(f'skip {d}: no mode (frame generation unavailable or an unsupported rate pair)', file=sys.stderr)
            continue
        dev, period = device_of(summ), 1000.0 / float(summ.get('presentRateHz', 60))
        on_battery = power_state(summ) == 'unplugged'   # power / mJ cells only from battery launches
        if any(n in d for n in no_power): on_battery = False   # E2 (slot level) dropped this launch's energy
        # E1 per constant workload (energy_rule.py, addendum 2026-10-26): tripped units give no power samples
        bad = tripped_frames(os.path.join(d, 'frames.csv'))[0] if on_battery else set()
        if scheduled:   # FG = the job's own frame generation; its N30/N60 frames have the FG model loaded but idle
            pipe = summ.get('frameGenPipeline') or 'SERIAL'
            pref = (summ.get('frameGenBackend') or {}).get('preference') or ''
            fg_name = f'FG-{pipe}' + ('-LP' if pref == 'PREFER_LOW_POWER' else '')
        seen, prev, since, cur_switch = set(), None, None, None
        last_p, last_w = None, None
        for r in rows:
            w_now = num(r.get('wall_s')); held = (last_p, w_now - last_w) if w_now is not None and last_w is not None else None
            last_p, last_w = num(r.get('power_w')), w_now
            mode = (fg_name if r['mode'] == 'FG' else r['mode']) if scheduled else base
            t = num(r.get('sim_s'), 0.0)
            if prev is not None and mode != prev:
                cur_switch = switch[(dev, prev, mode)]; cur_switch['switches'] += 1; since = t
            prev = mode
            k = int(num(r.get('light_loop'), num(cfg.get('lightLoop'), 0)))
            if since is not None and t - since < settle_s:   # settle frames: the switch's cost, not the mode's
                cur_switch['frames'] += 1; cur_switch['lateFrames'] += late(r, period); cur_switch['framesByK'][(mode, k)] += 1
                continue
            if any(n in d for n in switch_only):   # a switch series: its steady frames are not a cost-table workload,
                sw_steady[(dev, mode, k)][0] += 1; sw_steady[(dev, mode, k)][1] += late(r, period)   # only its own steady rate
                continue
            key = (dev, mode, k, int(num(r.get('thermal_state'), -1)) if thermal else None)
            cells[key].add(r, period, d, seen, on_battery and int(r['frame']) not in bad, held)
    table = {'thermalKeyed': thermal, 'settleS': settle_s, 'filters': {'render': render, 'power': power, 'test': test, 'noPower': list(no_power)},
             'cells': [], 'switches': []}
    for (dev, mode, k, th), c in sorted(cells.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
        table['cells'].append({'device': dev, 'mode': mode, 'lightLoop': k, 'thermal': th, **c.summary()})
    # AS11 (DA-20261126-1): the switch cost is the late frames in the settle window BEYOND the destination mode's steady
    # late share (cells at the same k); before 2026-11-28 the gross count (136 / 15 = 9.07) was added on top of the steady
    # share, counting the steady late frames twice. Gross stays as grossLatePerSwitch.
    # Steady share from the same switch series where it has steady frames of that mode (same launch, same state), else
    # from the cost-table cell.
    # CC-20261128-1 M5(1): with --thermal the cells are split by thermal state; pool them per (device, mode, k) by frames
    pool = defaultdict(lambda: [0.0, 0.0])
    for c in table['cells']:
        if c['lateFrac'] is not None and c['frames']:
            pool[(c['device'], c['mode'], c['lightLoop'])][0] += c['frames']; pool[(c['device'], c['mode'], c['lightLoop'])][1] += c['lateFrac'] * c['frames']
    lf = {key: n_late / n for key, (n, n_late) in pool.items() if n}
    lf.update({key: n_late / n for key, (n, n_late) in sw_steady.items() if n})
    for (dev, a, b), s in sorted(switch.items()):
        expected = sum(n * (lf.get((dev, m, k)) or 0.0) for (m, k), n in s['framesByK'].items())
        missing = [f'{m} k={k}' for (m, k) in s['framesByK'] if (dev, m, k) not in lf]
        sw = s['switches']
        table['switches'].append({'device': dev, 'from': a, 'to': b, 'switches': sw, 'lateFrames': s['lateFrames'],
                                  'frames': s['frames'], 'expectedSteadyLate': expected, 'missingSteadyCells': missing,
                                  'grossLatePerSwitch': s['lateFrames'] / sw if sw else None,
                                  'extraLatePerSwitch': max(0.0, (s['lateFrames'] - expected) / sw) if sw else None})
    return table


def markdown_table(table):
    """The cells as one Markdown table: late % and mean interval are the pacing columns, GPU ms p50 the cost, P and
    mJ/frame only where the job had battery power (Android, unplugged under the frozen rule)."""
    f = table.get('filters') or {}
    lines = [f"Cost table: render {f.get('render') or 'any'}, power {f.get('power') or 'any'}, settle {table['settleS']} s",
             '', '| Device | Mode | k | Launches | Late % | Interval ms | GPU ms/frame (mean) | GPU p50 ms (rendered) | P W | mJ/frame |',
             '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    fmt = lambda v, d=1: '' if v is None else f'{v:.{d}f}'
    for c in sorted(table['cells'], key=lambda c: (c['device'], c['lightLoop'], latency(c['mode']), c['mode'])):
        lines.append(f"| {c['device']} | {c['mode']} | {c['lightLoop']} | {c['jobs']} | {fmt(100 * c['lateFrac'])} | "
                     f"{fmt(c['intervalMsMean'])} | {fmt(c['gpuMsMean'])} | {fmt(c['gpuMsRenderedP50'])} | {fmt(c['powerW'], 2)} | {fmt(c['mJPerFrame'])} |")
    return '\n'.join(lines)


def windows(trace_dir, window_s):
    summ, cfg, run, rows = load_job(trace_dir)
    by = defaultdict(list)
    for r in rows:
        by[int(num(r.get('sim_s'), 0.0) // window_s)].append(r)
    out = []
    med = statistics.median(len(v) for v in by.values()) if by else 0
    for w in sorted(by):
        rs = by[w]
        if len(rs) < 0.5 * med:   # AS11: a partial end bin (e.g. 2 rows) is not a window
            print(f'window {w}: {len(rs)} frames < half the median {med:g}: dropped', file=sys.stderr); continue
        k = Counter(int(num(r.get('light_loop'), num(cfg.get('lightLoop'), 0))) for r in rs).most_common(1)[0][0]
        th = max(int(num(r.get('thermal_state'), -1)) for r in rs)
        late_n = sum(late(r, 1000.0 / float(summ.get('presentRateHz', 60))) for r in rs)
        w0, w1, s0, s1 = num(rs[0].get('wall_s')), num(rs[-1].get('wall_s')), num(rs[0].get('sim_s')), num(rs[-1].get('sim_s'))
        speed = (s1 - s0) / (w1 - w0) if None not in (w0, w1, s0, s1) and w1 > w0 else None
        out.append({'k': k, 'thermal': th, 'frames': len(rs), 'obsLate': late_n, 'obsLateFrac': late_n / len(rs), 'obsSpeed': speed,
                    'w0': w0, 'w1': w1, 's0': s0, 's1': s1})
    return summ, cfg, rows, out


def replay(table, traces, window_s, late_max, lmaxes, delta, hysteresis, allow_n30, validate, exclude=(), objective='auto'):
    cells = {}
    table = {**table, 'cells': [c for c in table['cells'] if c['mode'] not in exclude]}
    for c in table['cells']:
        cells[(c['device'], c['mode'], c['lightLoop'], c['thermal'])] = c
    sw = {(s['device'], s['from'], s['to']): s for s in table['switches']}
    for trace in traces:
        summ, cfg, rows, wins = windows(trace, window_s)
        dev = device_of(summ)
        modes = sorted({m for (d, m, _, _) in cells if d == dev}, key=lambda m: (latency(m), m))
        choices = [m for m in modes if allow_n30 or m != 'N30']   # what the oracle and the policies may pick
        period = 1000.0 / float(summ.get('presentRateHz', 60))
        # One unit per device: energy when every cell of it has power (Android energy runs), else GPU ms.
        has_energy = all(c['mJPerFrame'] is not None for c in table['cells'] if c['device'] == dev)
        if objective == 'energy' and not has_energy:
            lacking = sorted({c['mode'] for c in table['cells'] if c['device'] == dev and c['mJPerFrame'] is None})
            sys.exit(f'--objective energy: cells without energy in modes {lacking}; exclude them with --exclude-modes')
        use_energy = has_energy if objective == 'auto' else objective == 'energy'
        print(f'\n== trace {trace}  device {dev}  {len(wins)} windows of {window_s:g} s  modes {", ".join(modes)}')
        print(f'objective: {"energy (mJ/frame)" if use_energy else "GPU ms"}'
              f'{" (auto: a cell lacks energy)" if objective == "auto" and not use_energy else ""}; excluded modes: {", ".join(exclude) or "none"}')

        def cell(mode, w):
            th = w['thermal'] if table['thermalKeyed'] else None
            return cells.get((dev, mode, w['k'], th)) or (cells.get((dev, mode, w['k'], None)) if th is not None else None)

        def cost(mode, w):   # energy where measured, else GPU ms: the quantity a policy minimises
            c = cell(mode, w)
            if c is None: return None
            return c['mJPerFrame'] if use_energy else c['gpuMsMean']

        def ok(mode, w, lmax):
            c = cell(mode, w)
            # on time as in §5.3: late fraction within the limit AND speed >= 0.99 (mean interval <= period / 0.99);
            # a mode that renders a steady 48 fps has no "late" frames but is not on time (added 2026-10-26)
            return (c is not None and c['lateFrac'] is not None and c['lateFrac'] <= late_max and latency(mode) <= lmax
                    and c['intervalMsMean'] is not None and c['intervalMsMean'] <= period / 0.99)

        def switch_cost(a, b):
            s = sw.get((dev, a, b))
            return (s['extraLatePerSwitch'] or 0.0) if s else 0.0

        def evaluate(name, seq):
            frames = late_frames = 0.0; energy = []; lat = []; switches = 0; missing = 0; last = None
            for i, (m, w) in enumerate(zip(seq, wins)):
                c = cell(m, w) if m else None
                if c is None:
                    missing += 1; continue
                frames += w['frames']; late_frames += c['lateFrac'] * w['frames']
                if c['mJPerFrame'] is not None: energy.append((c['mJPerFrame'], w['frames']))
                lat += [latency(m)] * w['frames']
                # CC M5(3): a switch across a gap of infeasible windows counts (as the oracle charges it)
                if last is not None and last != m:
                    switches += 1; late_frames += switch_cost(last, m)
                last = m
            mj = sum(e * n for e, n in energy) / sum(n for _, n in energy) if energy and len(energy) == len(wins) - missing else None
            minutes = len(wins) * window_s / 60
            return {'policy': name, 'mJPerFrame': mj, 'latePct': 100 * late_frames / frames if frames else None,
                    'latencyMean': statistics.fmean(lat) if lat else None,
                    'latencyP99': sorted(lat)[int(0.99 * (len(lat) - 1))] if lat else None,
                    'switchesPerMin': switches / minutes if minutes else None, 'missingWindows': missing}

        def oracle(lmax):
            # Viterbi over windows: minimise the summed per-window cost; a switch costs its extra late frames,
            # weighted by the cheapest per-frame cost so energy and late frames share a unit.
            best = {}
            for i, w in enumerate(wins):
                nxt = {}
                for m in choices:
                    if not ok(m, w, lmax): continue
                    c = cost(m, w) * w['frames']
                    if i == 0 or not best:
                        nxt[m] = (c, [m]); continue
                    cands = [(pc + c + switch_cost(pm, m) * (cost(m, w) or 0), path + [m]) for pm, (pc, path) in best.items()]
                    nxt[m] = min(cands, key=lambda x: x[0])
                if not nxt:   # nothing feasible here: keep paths alive with a gap
                    nxt = {m: (pc, path + [None]) for m, (pc, path) in best.items()} or {None: (0.0, [None] * (i + 1))}
                best = nxt
            return min(best.values(), key=lambda x: x[0])[1] if best else []

        def threshold(lmax, energy_aware):
            seq, cur, want_n, want_m = [], None, 0, None
            for w in wins:
                n60 = cell('N60', w)
                fg_needed = n60 is None or n60['gpuMsMean'] is None or n60['gpuMsMean'] > (1 - delta) * period
                if fg_needed:
                    fgs = [m for m in choices if m.startswith('FG-') and ok(m, w, lmax)]
                    if energy_aware:
                        fgs = [m for m in fgs if cell(m, w)['mJPerFrame'] is not None]
                        target = min(fgs, key=lambda m: cell(m, w)['mJPerFrame']) if fgs else 'N60'
                    else:
                        target = min(fgs, key=lambda m: (latency(m), cost(m, w))) if fgs else 'N60'
                    # no FG pipeline holds pacing here: the rule stays native (it cannot do better), so the window
                    # counts as N60, not as missing (2026-10-22; before, every such window was dropped)
                else:
                    target = 'N60'
                if cur is None or target == cur:
                    cur, want_n, want_m = target, 0, None
                else:   # CC M5(4): the hysteresis counts consecutive windows that want the SAME other mode
                    want_n = want_n + 1 if target == want_m else 1; want_m = target
                    if want_n >= hysteresis: cur, want_n, want_m = target, 0, None
                seq.append(cur)
            return seq

        def ok_any(mode, w):
            return ok(mode, w, 99)

        for lmax in lmaxes:
            res = [evaluate(f'fixed {m}', [m] * len(wins)) for m in modes]
            orc = evaluate('oracle', oracle(lmax)); res.append(orc)
            res.append(evaluate(f'threshold d={delta:g} h={hysteresis}', threshold(lmax, False)))
            if use_energy:
                res.append(evaluate('energy-aware', threshold(lmax, True)))
            print(f'-- Lmax {lmax} periods, late <= {100 * late_max:g} %')
            print(f'{"policy":28} {"mJ/frame":>9} {"late %":>7} {"lat mean":>8} {"lat p99":>7} {"sw/min":>7} {"gap":>7} {"miss":>5}')
            for r in res:
                gap = (100 * (r['mJPerFrame'] / orc['mJPerFrame'] - 1)) if r['mJPerFrame'] and orc['mJPerFrame'] else None
                f = lambda v, p=2: '-' if v is None else f'{v:.{p}f}'
                print(f'{r["policy"]:28} {f(r["mJPerFrame"]):>9} {f(r["latePct"]):>7} {f(r["latencyMean"]):>8} '
                      f'{f(r["latencyP99"], 0):>7} {f(r["switchesPerMin"]):>7} {(f(gap, 1) + "%") if gap is not None else "-":>7} {r["missingWindows"]:>5}')
        if validate:
            own = job_mode(summ, cfg)
            if own is None:
                print('validate: the trace has no single fixed mode'); continue
            rep = evaluate(f'replay {own}', [own] * len(wins))
            # CC M5(2): measured energy only for a battery trace, without its E1-tripped units (as the cost table)
            batt = power_state(summ) == 'unplugged'
            bad = tripped_frames(os.path.join(trace, 'frames.csv'))[0] if batt else set()
            # CC-20261128-2 M6: measured = this trace alone, cut into the cost table's (k) cells, frame-weighted like the
            # replay; a launch marked rejected gives no measured energy; E1-excluded units are counted in the output
            rejected = (load_job(trace)[2] or {}).get('rejected')
            byk = defaultdict(Cell); seens = defaultdict(set); last_p = last_w = None; all_c = Cell(); n_bad = len(bad)
            for r in rows:
                w_now = num(r.get('wall_s')); kk = int(num(r.get('light_loop'), num(cfg.get('lightLoop'), 0)))
                held = (last_p, w_now - last_w) if w_now is not None and last_w is not None else None
                keep = batt and not rejected and int(r['frame']) not in bad
                byk[kk].add(r, period, trace, seens[kk], keep, held); all_c.add(r, period, trace, set(), False, None)
                last_p, last_w = num(r.get('power_w')), w_now
            m = all_c.summary(); parts = [c.summary() for c in byk.values()]
            if all(c['mJPerFrame'] is not None for c in parts) and parts:
                m['mJPerFrame'] = sum(c['mJPerFrame'] * c['frames'] for c in parts) / sum(c['frames'] for c in parts)
            else:
                m['mJPerFrame'] = None
            pred_ok = sum(1 for w in wins if ok_any(own, w))
            obs_ok = sum(1 for w in wins if w['obsLateFrac'] <= late_max and w['obsSpeed'] is not None and w['obsSpeed'] >= 0.99)
            # the per-window test is strict at 1-s windows (~60 frames: one late frame is 1.7 %); the unit test applies the
            # same rule to each run of windows at one k (the cost table's granularity) and counts the windows of passing runs
            units, cur_u = [], None
            for w in wins:
                if cur_u is None or w['k'] != cur_u[0]['k']: cur_u = [w]; units.append(cur_u)
                else: cur_u.append(w)
            obs_unit = 0
            for u in units:
                n = sum(w['frames'] for w in u); nl = sum(w['obsLate'] for w in u)
                sp = ((u[-1]['s1'] - u[0]['s0']) / (u[-1]['w1'] - u[0]['w0'])
                      if None not in (u[0]['s0'], u[-1]['s1'], u[0]['w0'], u[-1]['w1']) and u[-1]['w1'] > u[0]['w0'] else None)
                if n and nl / n <= late_max and sp is not None and sp >= 0.99: obs_unit += len(u)
            print(f'validate {own}: replay mJ/frame {rep["mJPerFrame"]} late {rep["latePct"]} %  |  measured mJ/frame '
                  f'{m["mJPerFrame"]} late {100 * m["lateFrac"] if m["lateFrac"] is not None else None} %  '
                  f'(E1-excluded frames {n_bad}{"; launch rejected: " + str(rejected)[:40] if rejected else ""})')
            print(f'validate {own}: windows on time predicted from the cells {pred_ok}/{len(wins)}, observed in the trace '
                  f'{obs_ok}/{len(wins)} (late <= {100 * late_max:g} % and speed >= 0.99 per window), per constant-k run '
                  f'{obs_unit}/{len(wins)} ({len(units)} runs){"" if batt else "; not a battery trace: no measured energy"}')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    t = sub.add_parser('table'); t.add_argument('paths', nargs='+'); t.add_argument('-o', '--out')
    t.add_argument('--thermal', action='store_true'); t.add_argument('--settle', type=float, default=1.0)
    t.add_argument('--render', help='keep only jobs rendered at WxH, e.g. 720x1280')
    t.add_argument('--power', choices=['any', 'unplugged', 'charging'], default='any', help='keep only jobs in this battery state')
    t.add_argument('--test', help='keep only jobs whose testId matches this regex')
    t.add_argument('--md', action='store_true', help='also print the cells as a Markdown table (paper §7.2)')
    t.add_argument('--no-power', default='', help='comma-separated run ids whose energy E2 dropped (energy_rule.py --units)')
    t.add_argument('--switch-only', default='', help='comma-separated run ids that only give the switch cost (a switch series), not cells')
    r = sub.add_parser('replay'); r.add_argument('table'); r.add_argument('traces', nargs='+')
    r.add_argument('--window', type=float, default=1.0); r.add_argument('--late-max', type=float, default=0.01)
    r.add_argument('--lmax', default='1,2,3'); r.add_argument('--delta', type=float, default=0.1)
    r.add_argument('--hysteresis', type=int, default=2); r.add_argument('--allow-n30', action='store_true')
    r.add_argument('--validate', action='store_true')
    r.add_argument('--exclude-modes', default='', help='comma-separated modes to leave out (e.g. one without power cells)')
    r.add_argument('--objective', choices=['auto', 'energy', 'gpu'], default='auto',
                   help='what the oracle minimises; auto = energy only if every cell of the device has it (printed)')
    a = ap.parse_args()
    print('# ' + ' '.join(sys.argv), file=sys.stderr if a.cmd == 'table' else sys.stdout)
    if a.cmd == 'table':
        tab = build_table(a.paths, a.thermal, a.settle, a.render, a.power, a.test, [x for x in a.no_power.split(',') if x],
                          [x for x in a.switch_only.split(',') if x])
        if a.md:
            print(markdown_table(tab))
        text = json.dumps(tab, indent=1)
        if a.out:
            with open(a.out, 'w') as f: f.write(text + '\n')
        else:
            print(text)
        print(f'{len(tab["cells"])} cells, {len(tab["switches"])} switch kinds', file=sys.stderr)
    else:
        with open(a.table) as f: tab = json.load(f)
        replay(tab, job_dirs(a.traces), a.window, a.late_max, [int(x) for x in a.lmax.split(',')], a.delta, a.hysteresis, a.allow_n30, a.validate, [x for x in a.exclude_modes.split(',') if x], a.objective)


if __name__ == '__main__':
    main()
