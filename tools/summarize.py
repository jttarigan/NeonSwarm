#!/usr/bin/env python3
"""Prints a compact table from one or more benchmark result directories.
Usage: tools/summarize.py [--no-frames] results/<runId> [...]   (std-lib only)
--no-frames accepts jobs without frames.csv (the released summaries); their gpu percentiles stay blank.
All numbers come from summary.json / frames.csv written on the device; nothing is recomputed differently.
Columns added with frame generation (blank / nan / '-' on result dirs that predate them):
  fg     = summary frameGenMode (NONE/METALFX/COREML/NNAPI) + '/F' when frameGenModel is FUSION (the trained
           interpolator; BLEND = the v1 average, no suffix) + '+A' when frameGenPipeline is ASYNC (compose +
           present of the generated frame one slot later) or '+A2' for ASYNC2 (two slots later). A configured mode with gen 0 means the
           backend fell back to re-present on that device — it is NOT a control run.
  gpu/rf = p50 of the GPU time per rendered frame: the draw that renders it + the draws until the next one
           (frames.csv gpu_ms, measure phase). The per-pair cost whatever the pipeline puts in which draw
           (SERIAL: scene+FG passes+gen present, then the re-present; ASYNC: real present+scene+prep+pack, then
           compose+gen present) — compare SERIAL and ASYNC here, not on gpu p50.
  gen    = measure.generatedFrames (frame-generator output frames in the measure phase).
  fg p50 = measure.fgMs.p50, frame-generator compute wall ms per generated frame (Android: the NNAPI
           compute() call; GPU copies in/out of the NPU buffers are in gpu_ms). nan when nothing was generated.
  caps   = device capabilities. iOS: gf<N> highest Apple GPU family, FI MetalFX frame interpolation
           (1/0, '-' when not queryable), ANE<N> Neural Engine cores. Android: nnapi <N> accelerator devices
           of <M> NNAPI devices. '-' on result dirs that predate the keys.
  intr   = number of summary.interruptions (app lost focus, surface lost, memory warning, charger/battery-saver
           change …) with '!' when any fell in the measure phase; '-' on result dirs that predate the key.
  build  = build.gitSha (7 chars, '!' = built from a dirty tree); state = stateStart batteryState[/lp = Low Power][/refreshHz].
  pres p99 / pdrop = measure.presentedIntervalMs.p99 (true presentation interval from
           MTLDrawable.presentedTime, iOS only; nan elsewhere) and longPresentedFrames (true drops)."""
import csv, json, os, statistics, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import need_data  # noqa: E402

def pct(v, p):
    if not v: return float('nan')
    v = sorted(v); k = (len(v) - 1) * p / 100; lo = int(k); hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)

def caps(dev):
    gf, fi, ane = dev.get('metalGpuFamily'), dev.get('metalfxFrameInterpolation'), dev.get('neuralEngineCores')
    if dev.get('nnapiDevices') is not None:
        return f"nnapi {sum(d.get('type') == 'ACCELERATOR' for d in dev['nnapiDevices'])}acc/{len(dev['nnapiDevices'])}"
    if gf is None and fi is None and ane is None: return '-'
    spec = dev.get('neuralEngineCoresSpec')   # Core ML's count / spec sheet's, shown only when they differ
    ane_s = f"{ane if ane is not None else '-'}" + (f"/{spec}" if spec is not None and spec != ane else '')
    return f"gf{gf if gf is not None else '-'} FI{'-' if fi is None else int(bool(fi))} ANE{ane_s}"

def main(paths):
    no_frames = '--no-frames' in paths; paths = [p for p in paths if p != '--no-frames'] or ['results']
    need_data.need_dirs(paths)
    for p in paths:
        if not need_data.job_dirs(p): need_data.stop(f'no <job>/summary.json in {p} (give the run folder)')
    if not no_frames: need_data.need_frames(paths)
    print(f"{'test':<18}{'dev':<14}{'res':<10}{'r/p Hz':<8}{'fg':<11}{'frames':>7}{'gen':>6}{'long':>5}{'int p50':>8}{'int p99':>8}{'pres p99':>9}{'pdrop':>6}{'cpu p50':>9}{'gpu p50':>8}{'gpu p99':>8}{'gpu/rf':>8}{'fg p50':>8}{'part':>7}{'enem':>6}{'thermal':>8}{'intr':>5}  {'caps':<15} {'build':<9} {'state':<12} event")
    stale = False
    for root in paths:
        for d in sorted(os.listdir(root)):
            sp = os.path.join(root, d, 'summary.json'); fp = os.path.join(root, d, 'frames.csv')
            if not os.path.exists(sp): continue
            s = json.load(open(sp)); m = s['measure']
            pairs = []                               # GPU per rendered frame: its render draw + the draws until the next
            if os.path.exists(fp):
                rows = [r for r in csv.DictReader(open(fp)) if r['phase'] == 'measure']
                gpu = [float(r['gpu_ms']) for r in rows if r['gpu_ms']]
                acc = None
                for r in rows:
                    if r['rendered'] == '1':
                        if acc is not None: pairs.append(acc)
                        acc = 0.0
                    if acc is not None: acc = acc + float(r['gpu_ms']) if r['gpu_ms'] else None
            else:
                gpu = []; print(f"{d}: frames.csv missing (gpu percentiles blank)", file=sys.stderr)
            dev = s['device']['modelIdentifier'] + ('(sim)' if s['device']['isSimulator'] else '')
            g = lambda k, f='p50': (m.get(k) or {}).get(f, float('nan'))   # null or absent series (pre-FG runs lack fgMs) -> nan
            # Runs written before the cpu_encode_ms definition note existed used a wider span (could include waits).
            old_cpu = not any(str(n).startswith('cpu_encode_ms') for n in s.get('notes', []))
            stale = stale or old_cpu
            b = s.get('build') or {}; sha = (b.get('gitSha') or '')[:7] or '-'; sha += '!' if b.get('gitDirty') else ''
            st = s.get('stateStart') or {}; state = (st.get('batteryState') or '-')[:7] + ('/lp' if st.get('lowPowerMode') else '') + (f"/{st['refreshHz']}Hz" if st.get('refreshHz') else '')
            ints = s.get('interruptions'); intr = '-' if ints is None else f"{len(ints)}{'!' if any(i.get('phase') == 'measure' for i in ints) else ''}"
            print(f"{s['testId']:<18}{dev[:13]:<14}{str(s['renderWidth'])+'x'+str(s['renderHeight']):<10}{str(s['renderRateHz'])+'/'+str(s['presentRateHz']):<8}{(str(s.get('frameGenMode', ''))[:6] + ('/F' if s.get('frameGenModel') == 'FUSION' else '') + ('+A' if s.get('frameGenPipeline') == 'ASYNC' else '+A2' if s.get('frameGenPipeline') == 'ASYNC2' else '')):<11}"
                  f"{m['frames']:>7}{m.get('generatedFrames', ''):>6}{m['longFrames']:>5}{g('presentIntervalMs'):>8.2f}{g('presentIntervalMs','p99'):>8.2f}{g('presentedIntervalMs','p99'):>9.2f}{str(m.get('longPresentedFrames', '')):>6}{g('cpuEncodeMs'):>8.2f}{'*' if old_cpu else ' '}"
                  f"{pct(gpu,50):>8.2f}{pct(gpu,99):>8.2f}{pct(pairs,50):>8.2f}{g('fgMs'):>8.2f}{g('particles','mean'):>7.0f}{g('enemies','mean'):>6.0f}{m['thermalStateStart']:>4}->{m['thermalStateEnd']:<2}{intr:>5}  {caps(s['device']):<15} {sha:<9} {state:<12} {s['eventHash']}")
    if stale:
        print("* cpu p50 recorded before summary notes carried the cpu_encode_ms definition (pre-2026-09-08 span: iOS included in-flight/drawable waits; Android FG frames included the NPU wait).")

if __name__ == '__main__':
    main(sys.argv[1:] or ['results'])
