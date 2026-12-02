#!/usr/bin/env python3
"""Fig. 6 (§7): the POCO's four fixed-mode sessions under the k cycle — content level, whole-device power and the
mean frame interval over simulation time, with the replayed policies' choice.

  tools/fig6_sessions.py <session run dirs ...> [--no-power RUNID,...] [-o docs/figures/fig6-sessions.pdf]

Power = distinct battery readings (tools/energy_rule.py), averaged per 10 s of simulation time; readings in units the
per-unit E1 test rejects are left out, and a launch named in --no-power (E2) is drawn faded. Interval = mean
present_interval_ms per 10 s. Std-lib + matplotlib."""
import argparse, csv, glob, json, os, statistics, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from energy_rule import tripped_frames

BIN_S = 10.0
STYLE = {'N60': ('#1f77b4', '-'), 'FG-ASYNC': ('#ff7f0e', '-'), 'FG-ASYNC-LP': ('#9467bd', '-'),
         'FG-ASYNC2-LP': ('#2ca02c', '--')}


def mode_name(summ):
    if summ.get('frameGenMode', 'NONE') in (None, 'NONE'): return 'N60'
    pref = (summ.get('frameGenBackend') or {}).get('preference') or ''
    return f"FG-{summ.get('frameGenPipeline') or 'SERIAL'}" + ('-LP' if pref == 'PREFER_LOW_POWER' else '')


def load(run_dir):
    job = sorted(d for d in glob.glob(os.path.join(run_dir, '0[1-9]-*')) if os.path.exists(os.path.join(d, 'frames.csv')))[0]
    summ = json.load(open(os.path.join(job, 'summary.json')))
    bad = tripped_frames(os.path.join(job, 'frames.csv'))[0]
    # Power per bin = time integral of the logged power (sample and hold), kept frames only (AS02, 2026-11-28);
    # pw[b] = [energy J, seconds], drawn as J / s.
    k, pw, iv, last_p, last_w = {}, {}, {}, None, None
    for x in csv.DictReader(open(os.path.join(job, 'frames.csv'))):
        if x['phase'] != 'measure': continue
        b = int(float(x['sim_s']) // BIN_S)
        k.setdefault(b, int(x['light_loop'] or 0))
        if x['present_interval_ms']: iv.setdefault(b, []).append(float(x['present_interval_ms']))
        w = float(x['wall_s']) if x.get('wall_s') else None
        if last_p is not None and last_w is not None and w is not None and w > last_w and int(x['frame']) not in bad:
            acc = pw.setdefault(b, [0.0, 0.0]); acc[0] += last_p * (w - last_w); acc[1] += w - last_w
        last_p, last_w = (float(x['power_w']) if x['power_w'] else None), w
    return mode_name(summ), k, pw, iv


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('runs', nargs='+'); ap.add_argument('--no-power', default='')
    ap.add_argument('-o', '--out', default='docs/figures/fig6-sessions.pdf')
    a = ap.parse_args()
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    drop = [x for x in a.no_power.split(',') if x]
    fig, (ax0, ax1, ax2) = plt.subplots(3, 1, figsize=(7.0, 4.6), sharex=True, gridspec_kw={'height_ratios': [1, 2, 2]})
    sched = None
    for rd in a.runs:
        mode, k, pw, iv = load(rd)
        c, ls = STYLE.get(mode, ('k', '-'))
        faded = any(d in rd for d in drop)
        if sched is None: sched = k
        xs = sorted(b for b in pw if pw[b][1] > 0)
        ax1.plot([(b + 0.5) * BIN_S / 60 for b in xs], [pw[b][0] / pw[b][1] for b in xs], color=c, ls=ls, lw=0.9,
                 alpha=0.35 if faded else 1, label=mode + (' (energy dropped, E2)' if faded else ''))
        xs = sorted(iv)
        ax2.plot([(b + 0.5) * BIN_S / 60 for b in xs], [statistics.fmean(iv[b]) for b in xs], color=c, ls=ls, lw=0.9,
                 label=mode)
    bs = sorted(sched)
    ax0.step([b * BIN_S / 60 for b in bs], [sched[b] for b in bs], where='post', color='k', lw=1)
    for b in bs:   # k >= 192: no mode on time (late <= 1 % and speed >= 0.99) in any session
        if sched[b] >= 192: ax0.axvspan(b * BIN_S / 60, (b + 1) * BIN_S / 60, color='#d62728', alpha=0.12, lw=0)
    ax0.set_yticks([0, 64, 128, 192, 256]); ax0.set_ylabel('k', fontsize=8)
    ax0.set_title('energy-objective policies (threshold, energy-aware, oracle) choose N60 in every window; '
                  'shaded: k ≥ 192, no mode on time', fontsize=7)
    ax1.set_ylabel('device power (W)', fontsize=8); ax1.legend(fontsize=6, ncol=2, frameon=False, loc='upper left')
    ax2.axhline(1000 / 60, color='k', lw=0.8, ls=':')
    ax2.set_ylabel('mean frame interval (ms)', fontsize=8); ax2.set_xlabel('simulation time (min)', fontsize=8)
    for ax in (ax0, ax1, ax2):
        ax.tick_params(labelsize=7); ax.grid(alpha=0.25)
    fig.text(0.5, -0.01, '10-s bins; POCO X6 Pro on battery, 2026-10-24; power = whole-device BatteryManager, '
             'units rejected by the per-unit burst test left out; dotted = 16.7 ms (60 Hz)', ha='center', fontsize=6.5)
    fig.tight_layout()
    fig.savefig(a.out, bbox_inches='tight')
    fig.savefig(os.path.splitext(a.out)[0] + '.png', bbox_inches='tight', dpi=200)
    print(a.out)


if __name__ == '__main__':
    main()
