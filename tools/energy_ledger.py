#!/usr/bin/env python3
"""Table S11 (AS14, DA-20261126-1, 2026-11-28): one dated ledger row per Android launch whose energy the paper uses.
Per launch: date/time WIB, the table that uses it, app build, power state, panel refresh, brightness + auto, energy
session flag, idle check verdict, battery temperature first → last measure frame, highest thermal state, job-order
rotation, rejection (run.json `rejected`, shortened). Std-lib only.
Usage: tools/energy_ledger.py <table label>=<run dir>[,<run dir>...] [...]   (prints a Markdown table)"""
import csv, glob, json, os, sys
from datetime import datetime, timedelta


def launch(rd):
    run = json.load(open(os.path.join(rd, 'run.json')))
    jobs = sorted(d for d in glob.glob(os.path.join(rd, '0*')) if os.path.exists(os.path.join(d, 'summary.json')))
    work = [d for d in jobs if 'PRIMER' not in d] or jobs
    s0 = json.load(open(os.path.join(work[0], 'summary.json')))
    st = s0.get('stateStart') or {}
    temps, therm = [], []
    for d in work:
        with open(os.path.join(d, 'frames.csv'), newline='') as f:
            for r in csv.DictReader(f):
                if r.get('phase') != 'measure': continue
                if r.get('battery_temp_c'): temps.append(float(r['battery_temp_c']))
                if r.get('thermal_state') not in (None, ''): therm.append(int(float(r['thermal_state'])))
    ib = os.path.join(rd, 'idle_baseline.json')
    c = json.load(open(ib)).get('clean') if os.path.exists(ib) else 'none'
    idle = {True: 'clean', False: 'not clean (logged)', None: 'not measured', 'none': 'none'}[c]
    rid = os.path.basename(rd.rstrip('/'))
    t = datetime.strptime(rid[:19], '%Y-%m-%dT%H-%M-%S') + timedelta(hours=7)
    rej = run.get('rejected')
    return {'run': rid, 'wib': t.strftime('%Y-%m-%d %H:%M'), 'build': ((s0.get('build') or {}).get('gitSha') or '')[:7],
            'power': st.get('batteryState', '?'), 'hz': st.get('refreshHz', '?'),
            'bright': f"{st.get('brightness', 0):.3f}{' auto' if st.get('brightnessAuto') else ''}",
            'energy': 'yes' if run.get('energySession') else 'no', 'idle': idle,
            'temp': f"{temps[0]:.1f} → {temps[-1]:.1f}" if temps else '–', 'thermal': max(therm) if therm else '–',
            'rot': run.get('rotatedBy', 0), 'rej': ('rejected: ' + rej.split(':')[0][:48]) if rej else '–'}


def main():
    if len(sys.argv) < 2: print(__doc__); sys.exit(2)
    print('| Run (UTC id) | WIB | Used in | Build | Power | Panel Hz | Brightness | Energy session | Idle check | Battery °C | Thermal max | Rotation | Exclusion |')
    print('|---|---|---|---|---|---|---|---|---|---|---|---|---|')
    for arg in sys.argv[1:]:
        label, runs = arg.split('=', 1)
        for rd in runs.split(','):
            L = launch(rd)
            print(f"| `{L['run']}` | {L['wib']} | {label} | `{L['build']}` | {L['power']} | {L['hz']} | {L['bright']} | {L['energy']} | "
                  f"{L['idle']} | {L['temp']} | {L['thermal']} | {L['rot']} | {L['rej']} |")


if __name__ == '__main__':
    main()
