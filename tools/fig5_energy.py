#!/usr/bin/env python3
"""Fig. 5 (§6.3): energy per presented frame against late intervals, per job, for the NPU operating point × pipeline
launches of Table 9 (blend v1, POCO X6 Pro, on battery, rule-clean launches only).

  tools/fig5_energy.py <launch run dirs ...> [-o docs/figures/fig5-energy.pdf]

Per job: mJ per presented frame = mean whole-device power × mean present interval, both from the job's summary.json
(measure.powerW.mean, a per-frame mean, i.e. time-weighted; the same numbers as Table 9); late = present intervals
> 25 ms (1.5 periods at 60 Hz), as in Table 9. The preference comes from the launch's run.json (fgPreference), the
pipeline from the job name (-fg = SERIAL, -fg-async = ASYNC, none = re-present control). Prints the per-job values so the figure can be checked against Table 9. Std-lib + matplotlib."""
import argparse, csv, json, os, statistics

STYLE = {('lowpower', 'ASYNC'): ('#9467bd', 'o'), ('lowpower', 'SERIAL'): ('#9467bd', 's'),
         ('lowpower', 'control'): ('#9467bd', 'x'), ('sustained', 'ASYNC'): ('#ff7f0e', 'o'),
         ('sustained', 'SERIAL'): ('#ff7f0e', 's'), ('sustained', 'control'): ('#ff7f0e', 'x')}


def jobs(run_dir):
    pref = json.load(open(os.path.join(run_dir, 'run.json'))).get('fgPreference') or 'sustained'
    for j in sorted(os.listdir(run_dir)):
        f = os.path.join(run_dir, j, 'frames.csv')
        if not os.path.exists(f) or j.endswith('PRIMER'): continue
        pipe = 'ASYNC' if j.endswith('-fg-async') else 'SERIAL' if j.endswith('-fg') else 'control'
        iv = [float(x['present_interval_ms']) for x in csv.DictReader(open(f))
              if x['phase'] == 'measure' and x['present_interval_ms']]
        m = json.load(open(os.path.join(run_dir, j, 'summary.json')))['measure']
        yield pref, pipe, m['powerW']['mean'], m['presentIntervalMs']['mean'], sum(v > 25.0 for v in iv), len(iv)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('runs', nargs='+'); ap.add_argument('-o', '--out', default='docs/figures/fig5-energy.pdf')
    a = ap.parse_args()
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    pts = []
    for rd in a.runs:
        for pref, pipe, p, iv, late, n in jobs(rd):
            pts.append((pref, pipe, p * iv, 100 * late / n))
            print(f'{os.path.basename(rd)}  {pref:9} {pipe:7} {p:.2f} W  {iv:.2f} ms  {p * iv:.1f} mJ  late {late}/{n}')
    fig, ax = plt.subplots(figsize=(3.5, 2.8))
    seen = set()
    for pref, pipe, mj, late in pts:
        c, mk = STYLE[(pref, pipe)]
        lab = f"{'LOW_POWER' if pref == 'lowpower' else 'SUSTAINED'} {pipe}"
        ax.plot(late, mj, ls='', marker=mk, ms=5, color=c, mfc='none' if pipe == 'control' else c,
                label=None if lab in seen else lab)
        seen.add(lab)
    ax.set_xlabel('late intervals (% of presented, > 25 ms)', fontsize=8)
    ax.set_ylabel('mJ per presented frame', fontsize=8)
    ax.set_ylim(0, None); ax.set_xlim(-2, None)
    ax.tick_params(labelsize=7); ax.grid(alpha=0.25)
    ax.legend(fontsize=6, frameon=False, loc='upper right')
    fig.tight_layout()
    fig.savefig(a.out, bbox_inches='tight')
    fig.savefig(os.path.splitext(a.out)[0] + '.png', bbox_inches='tight', dpi=200)
    print(a.out)


if __name__ == '__main__':
    main()
