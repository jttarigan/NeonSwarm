#!/usr/bin/env python3
"""F19 (RE-20261201-1, revision plan of 2026-12-01): OS build and GPU driver per device, from the logs.

Scans every summary.json under results/android/NeonSwarmResults and results/ios/NeonSwarmResults, or, when there is none,
the released ones under data/summaries/ (simulator runs are skipped) and groups the jobs by device and by the (OS, GPU driver) pair the app logged in its summary.json "device"
block: Android = osIncremental (OEM build), osBuild, systemVersion, securityPatch, vulkanDevice (GPU, driver version,
Vulkan API); iOS = systemVersion (the app logs no iOS build number; the Metal driver ships with iOS). Also any
results/android/NeonSwarmResults/npu_probe.json. For each group: first and last run id, number of jobs.
Usage: tools/f19_versions.py [--md out.md]   (std-lib only)
"""
import argparse, glob, json, os, sys
from collections import OrderedDict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import need_data  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOTS = ['results/android/NeonSwarmResults', 'results/ios/NeonSwarmResults']
NAMES = {'Xiaomi 2311DRK48G': 'POCO X6 Pro', 'samsung SM-F971B': 'Galaxy Z Fold 8', 'iPhone13,2': 'iPhone 12',
         'iPhone18,2': 'iPhone 17 Pro Max', 'iPhone16,1': 'iPhone 15 Pro', 'samsung SM-T975': 'Galaxy Tab S7+',
         'samsung SM-P615': 'Galaxy Tab S6 Lite'}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0]); ap.add_argument('--md'); a = ap.parse_args()
    groups = OrderedDict(); poco = {}
    roots = [r for r in ROOTS if glob.glob(os.path.join(ROOT, r, '*', '*', 'summary.json'))]
    if not roots: roots = [r.replace('results/', 'data/summaries/', 1) for r in ROOTS]   # the released summaries
    for root in roots:
        for p in sorted(glob.glob(os.path.join(ROOT, root, '*', '*', 'summary.json'))):
            try: s = json.load(open(p))
            except Exception: continue
            d = s.get('device') or {}
            if not isinstance(d, dict) or d.get('isSimulator'): continue
            run = p.split(os.sep)[-3]
            model = d.get('modelIdentifier') or '?'
            if d.get('systemName') == 'Android' or d.get('vulkanDevice'):
                key = (NAMES.get(model, model), d.get('socModel') or d.get('hardware'), d.get('osIncremental'), d.get('osBuild'),
                       d.get('systemVersion'), d.get('securityPatch'), d.get('vulkanDevice'))
            else:
                key = (NAMES.get(model, model), d.get('metalDevice'), d.get('systemName', 'iOS') + ' ' + str(d.get('systemVersion')),
                       None, None, None, None)
            if model == 'Xiaomi 2311DRK48G':   # the 2026-11-11 factory reset: same OS build and driver before and after?
                side = 'pre' if run < '2026-11-11' else 'post'
                poco.setdefault(side, set()).add((d.get('osIncremental'), d.get('securityPatch'), d.get('vulkanDevice')))
            g = groups.setdefault(key, {'first': run, 'last': run, 'jobs': 0, 'runs': set()})
            g['first'] = min(g['first'], run); g['last'] = max(g['last'], run); g['jobs'] += 1; g['runs'].add(run)
    if not groups: need_data.stop('no summary.json under ' + ' or '.join(roots))
    L = ['| device | SoC / GPU | OS build (Android: osIncremental; iOS: version) | osBuild | Android / API | security patch | GPU (driver, API) | first run | last run | launches | jobs |',
         '|---|---|---|---|---|---|---|---|---|---|---|']
    for k, g in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[1]['first'])):
        L.append('| ' + ' | '.join('–' if x is None else str(x) for x in k) + f" | {g['first']} | {g['last']} | {len(g['runs'])} | {g['jobs']} |")
    L += ['', 'POCO X6 Pro across the 2026-11-11 factory reset (distinct (osIncremental, securityPatch, vulkanDevice) logged):']
    for side in ('pre', 'post'):
        L.append(f"- {side}-reset: " + '; '.join(str(x) for x in sorted(poco.get(side, set()), key=str)))
    pre = {x for x in poco.get('pre', set()) if x[0]}
    L.append('- identical before and after (ignoring the early runs that logged no osIncremental): '
             + ('not checked, no logged build on one side' if not pre or not poco.get('post') else 'yes' if pre == poco['post'] else 'NO'))
    probe = os.path.join(ROOT, 'results/android/NeonSwarmResults/npu_probe.json')
    if os.path.exists(probe):
        try:
            pj = json.load(open(probe))
            L += ['', 'npu_probe.json device fields: ' + json.dumps({k: v for k, v in (pj.get('device') or pj).items()
                                                                   if isinstance(v, (str, int, float)) and k in
                                                                   ('model', 'modelIdentifier', 'device', 'hardware', 'socModel',
                                                                    'osIncremental', 'osBuild', 'systemVersion', 'securityPatch',
                                                                    'vulkanDevice', 'fingerprint', 'osFingerprint')})]
        except Exception as e:
            L += ['', f'npu_probe.json unreadable: {e}']
    text = '\n'.join(L)
    print(text)
    if a.md: open(a.md, 'w').write(text + '\n')


if __name__ == '__main__':
    main()
