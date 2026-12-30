#!/usr/bin/env python3
"""Render-ready Excel workbooks for the data figures: the plotted data
plus one native Excel chart per panel, styled with a charting helper (excel_charts, not released: Numbers palette and
fonts, paper text sizes, horizontal gridlines only, round markers, decimal points) at the final printed size.

  tools/fig_xlsx.py            # writes docs/figures/fig4-breakeven.xlsx, fig5-energy.xlsx, fig6-sessions.xlsx

This script only fills workbooks (openpyxl). Excel draws every chart: render and compose with tools/fig_compose.sh
(needs Excel, closed). Sheets: d_<panel> = data, <fig>_<panel> = figure sheet (one chart, printed size),
<fig>_legend = legend-only chart laid on by compose, Notes = sources and every run dir per panel.

Data come from the figure scripts' own loaders: s53_table.collect (Fig. 4; the post-reset POCO panels use the run
lists of tools/table4_boundary.py, i.e. the launches behind Table 4), fig5_energy.jobs (Fig. 5), fig6_sessions.load
(Fig. S1). Fig. 4's post-reset points are checked against Table 4 in the study text (s5, not released) (read only); the check is
printed and written to the Notes sheet. Colours: one per mode in every figure (MODE_COLOR)."""
import copy, csv, json, os, re, statistics, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.environ.get("EXCEL_CHARTS", "excel_charts"))
from openpyxl import Workbook
from openpyxl.chart.layout import Layout, ManualLayout
from openpyxl.chart.marker import DataPoint, Marker
from openpyxl.chart.series import SeriesLabel
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.drawing.line import LineProperties
from openpyxl.drawing.text import Font as DFont
from openpyxl.styles import Font
from numbers_style import (EMU_PT, MUTED, PALETTE, PAPER, add_xy_series, chart_page, legend_chart, lighter, plot_box,
                           scatter, style_axis)
import fig5_energy, fig6_sessions, ks_reanalysis, s53_table, table4_boundary as t4
from clock_vs_temp import Traces, job_record

ROOT = os.path.dirname(HERE)
AND = os.path.join(ROOT, 'results', 'android', 'NeonSwarmResults')
IOS = os.path.join(ROOT, 'results', 'ios', 'NeonSwarmResults')
OUT = os.path.join(ROOT, 'docs', 'figures')
S5 = os.path.join(ROOT, 'docs', 'study-text-s5.md')
FIG4_RUNS = ([os.path.join(AND, r) for r in ('2026-10-18T17-15-01Z', '2026-10-20T06-30-18Z', '2026-10-20T12-57-28Z',
              '2026-10-20T13-43-19Z', '2026-10-21T08-42-33Z', '2026-10-25T08-00-43Z', '2026-10-25T08-04-03Z',
              '2026-10-25T08-07-23Z', '2026-10-25T08-10-55Z')]
             + [os.path.join(IOS, r) for r in ('2026-10-18T17-11-22', '2026-10-20T14-22-59', '2026-10-21T06-40-52')])
# Post-reset POCO boundary cells = Table 4's launches (tools/table4_boundary.py): 11-25 x3, 11-29 P1 x3, 12-01 N03 x6.
FIG4_POST = [(lab, runs) for lab, runs in t4.SITTINGS[1:]] + [t4.N03]
FIG4_POST_MODES = ('N60', 'FG-SERIAL', 'FG-ASYNC', 'FG-ASYNC2')     # Table 4's columns (N30 jobs of 11-25 not plotted)
# 12-03 one-state SWEEP (battery, 740 MHz p50; option B, the author 12-03: the paper shows the POCO after its reset only)
FIG4_SWEEP = ('2026-12-03 SWEEP, battery', ['2026-12-03T04-56-25Z', '2026-12-03T05-10-16Z', '2026-12-03T05-22-52Z'])
# 12-03 ORIGINAL W set (primary, decision A 12-04): W2 = default (SUSTAINED + burst), W3 = LOW_POWER; blend jobs + controls
FIG5_RUNS = [os.path.join(AND, r) for r in ('2026-12-03T03-21-37Z', '2026-12-03T03-43-30Z', '2026-12-03T04-09-52Z',
                                            '2026-12-03T03-27-41Z', '2026-12-03T03-50-47Z', '2026-12-03T04-15-46Z')]
# 12-03 REPEAT W set (sensitivity check, prereg rule 3; docs/ks/w_sets_20261203.json 'repeat'): drawn hollow beside it
FIG5_REPEAT = [os.path.join(AND, r) for r in ('2026-12-03T07-22-03Z', '2026-12-03T07-45-28Z', '2026-12-03T08-07-45Z',
                                              '2026-12-03T07-29-33Z', '2026-12-03T07-51-38Z', '2026-12-03T08-13-46Z')]
# The five post-reset 25-min sessions (two days: 11-29 at ~601 MHz, 12-03/12-04 at 740 MHz p50)
FIG6_RUNS = [os.path.join(AND, r) for r in ('2026-11-29T10-15-44Z', '2026-11-29T10-46-33Z', '2026-12-03T08-30-05Z',
                                            '2026-12-04T06-10-00Z', '2026-12-04T07-04-21Z')]
FIG6_NO_POWER = None                        # energy_rule --units: no session dropped by E2 (tripped units left out)

# One colour per mode in every figure (Numbers palette: blue, green, grey, amber, red, magenta, light blue).
BLUE, GREEN, GREY, AMBER, RED, MAGENTA, LBLUE = PALETTE
MODE_COLOR = {'N60': BLUE, 'FG-SERIAL': RED, 'FG-ASYNC': AMBER, 'FG-ASYNC2': GREEN, 'N30': GREY,
              'FG-ASYNC-LP': MAGENTA, 'FG-ASYNC2-LP': GREEN,
              'sustained': AMBER, 'lowpower': MAGENTA}      # Fig. 5: SUSTAINED = the default (ASYNC) operating point
MODE_SYMBOL = {'N60': 'circle', 'FG-SERIAL': 'square', 'FG-ASYNC': 'triangle', 'FG-ASYNC2': 'diamond', 'N30': 'x'}
MODE_LABEL = {'N60': 'native 60 Hz', 'FG-SERIAL': 'FG SERIAL', 'FG-ASYNC': 'FG ASYNC', 'FG-ASYNC2': 'FG ASYNC2',
              'N30': 'native 30 Hz'}
REF = MUTED                                 # 16.7 ms line: dotted, muted grey (plugged runs use dashed lines)
TICK = dict(sz=PAPER['tick'], label_sz=PAPER['label'], color=MUTED)
FONT, BOLD = Font(name='Helvetica Neue', size=10), Font(name='Helvetica Neue', size=10, bold=True)


# ---------------------------------------------------------------- helpers
def sheet_rows(ws, header, rows):
    ws.append(header)
    for r in rows: ws.append(r)
    for row in ws.iter_rows():
        for c in row: c.font = BOLD if c.row == 1 else FONT
    for i, h in enumerate(header): ws.column_dimensions[ws.cell(1, i + 1).column_letter].width = max(10, len(str(h)) + 2)


def notes(wb, lines):
    ws = wb.create_sheet('Notes')
    for ln in lines: ws.append([ln])
    for row in ws.iter_rows():
        for c in row: c.font = FONT
    ws.column_dimensions['A'].width = 140


def block(ch, ws, xcol, ycol, r0, r1, title, color, symbol='circle', kind='lines+points', dash=None, hollow=()):
    """One series from rows r0..r1 (no header) of ws; hollow = 0-based point indexes drawn white-filled."""
    s = add_xy_series(ch, ws, xcol, ycol, r0 - 1, r1, 0, kind=kind, name_from_header=False, color=color, dash=dash,
                      marker_size=4, line_pt=1.2)
    s.tx = SeriesLabel(v=title)
    if 'points' in kind:
        s.marker.symbol = symbol
        if symbol in ('x', 'plus', 'star', 'dash'):        # line-drawn symbols take the line colour
            s.marker.graphicalProperties = GraphicalProperties(noFill=True, ln=LineProperties(solidFill=color,
                                                                                             w=int(0.9 * EMU_PT)))
    for i in hollow:
        dp = DataPoint(idx=i, spPr=copy.deepcopy(s.graphicalProperties),
                       marker=Marker(symbol=symbol, size=4, spPr=GraphicalProperties(
                           solidFill='FFFFFF', ln=LineProperties(solidFill=color, w=int(0.8 * EMU_PT)))))
        s.dPt.append(dp)
    return s


def ref_line(ch, ws, col, x0, x1, y, label):
    ws.cell(1, col, f'{label} x'); ws.cell(1, col + 1, label)
    ws.cell(2, col, x0); ws.cell(2, col + 1, y); ws.cell(3, col, x1); ws.cell(3, col + 1, y)
    return add_xy_series(ch, ws, col, col + 1, 1, 3, 0, kind='lines', color=REF, dash='sysDot', line_pt=0.75)


def cross_min(ch):
    """Each axis sits at the other axis' minimum (Excel's autoZero would put the y axis at x = 0 inside the plot)."""
    ch.x_axis.crosses = 'min'
    ch.y_axis.crosses = 'min'


def plain_helvetica_legend(ws):
    """README "Known Excel limits": Helvetica Neue legend text prints unevenly spaced; use plain Helvetica."""
    ch = ws._charts[0]
    for p in ch.legend.txPr.p:
        p.pPr.defRPr.latin = DFont(typeface='Helvetica')
        if p.endParaRPr is not None: p.endParaRPr.latin = DFont(typeface='Helvetica')


# ---------------------------------------------------------------- Fig. 4
def clock_state(rec):
    """GPU clock state of a job from its Perfetto trace (clock_vs_temp.job_record, as Table 4): '740' = 740 MHz
    ceiling held, '601' = 601 MHz ceiling, '740/601' = the ceiling fell from 740 to 601 for >= 10 % of the job."""
    if not rec or 'ceiling' not in rec: return 'no trace'
    if rec['ceiling'] <= 601: return '601'
    return '740/601' if rec.get('p601', 0) >= 10 else '740'


def fig4_rows():
    pre = [r for r in s53_table.collect(FIG4_RUNS) if r['mode'] in MODE_SYMBOL]      # CTRL (Fold 8 k256) not drawn
    traces = Traces(os.path.join(ROOT, 'results', 'android', 'perfetto'))
    post = []
    for lab, runs in FIG4_POST + [FIG4_SWEEP]:
        sweep = lab == FIG4_SWEEP[0]
        for r in s53_table.collect([os.path.join(AND, x) for x in runs]):
            if r['mode'] not in FIG4_POST_MODES or r['k'] not in ((192, 512) if sweep else (64, 128, 192, 256)): continue
            r['clock'] = clock_state(job_record(os.path.join(AND, r['run']), r['job'], traces))
            r['sitting'] = lab
            post.append(r)
    for r in pre:
        r['clock'] = f"p50 {r['clockMHz']}" if r.get('clockMHz') else '–'
        r['sitting'] = r['run'][:10]
    # Pre-reset POCO runs are not drawn (option B, the author 12-03); FIG4_RUNS still supplies the iOS and Fold 8 panels.
    pre = [r for r in pre if r['device'] != 'Poco X6 Pro']
    panels = [('a', 'POCO X6 Pro, 740 MHz', [r for r in post if r['clock'] == '740']),
              ('b', 'POCO X6 Pro, 601 MHz', [r for r in post if r['clock'] != '740']),
              ('c', 'iPhone 12', [r for r in pre if r['device'] == 'iPhone 12']),
              ('d', 'iPhone 17 Pro Max', [r for r in pre if r['device'] == 'iPhone 17 Pro Max']),
              ('e', 'Galaxy Z Fold 8', [r for r in pre if r['device'] == 'Galaxy Z Fold 8'])]
    return panels, post, pre


def parse_table4():
    """Table 4 of the study text (s5, not released): {(k, date label): {'n': n, mode: cell text}} (read only)."""
    txt = open(S5).read()
    i = txt.find('**Table 3 — POCO')
    if i < 0: i = txt.find('**Table 4')
    if i < 0: return None
    cols = ['N60', 'FG-SERIAL', 'FG-ASYNC', 'FG-ASYNC2']
    out = {}
    for line in txt[i:].splitlines()[1:]:
        if line.startswith('*Fig.') or line.startswith('**'): break
        c = [x.strip() for x in line.strip().strip('|').split('|')]
        if len(c) < 7 or not c[0].isdigit(): continue
        m = re.match(r'(.*?)\s*\(×(\d+)\)', c[1])
        out[(int(c[0]), m.group(1).strip())] = dict({'n': int(m.group(2))}, **dict(zip(cols, c[3:7])))
    return out


def _agree(txt, vals):
    """txt 'a' or 'a–b' agrees with min/max of vals at txt's own decimals."""
    parts = txt.split('–')
    lo, hi = parts[0], parts[-1]
    nd = lambda s: len(s.split('.')[1]) if '.' in s else 0
    return (abs(round(min(vals), nd(lo)) - float(lo)) < 1e-9 and abs(round(max(vals), nd(hi)) - float(hi)) < 1e-9)


def check_table4(pre, post):
    """Compare every Table 4 cell with the plotted launches: count, GPU ms per pair, late %, sim speed bracket."""
    tab = parse_table4()
    if tab is None: return ['Table 4 not found in the study text (s5, not released): no check']
    runs_of = {'11-25': t4.SITTINGS[1][1], '11-29': t4.SITTINGS[2][1], '12-01': t4.N03[1], '12-03': FIG4_SWEEP[1]}
    rows = pre + post
    msgs, cells = [], 0
    for (k, date), cell in sorted(tab.items()):
        if date[:5] < '11-11':   # pre-reset rows (10-25) are no longer drawn in Fig. 4 (option B): not compared
            msgs.append(f'k{k} {date}: pre-reset row, not drawn, not compared'); continue
        runs = runs_of.get(date[:5])
        if runs is None: msgs.append(f'k{k} {date}: no run list for this date'); continue
        for mode in ('N60', 'FG-SERIAL', 'FG-ASYNC', 'FG-ASYNC2'):
            rs = [r for r in rows if r['run'] in runs and r['k'] == k and r['mode'] == mode]
            txt = cell[mode]
            if txt in ('–', '-', ''):
                if rs: msgs.append(f'k{k} {date} {mode}: Table 4 "–" but {len(rs)} plotted')
                continue
            cells += 1
            m = re.match(r'^([\d.–]+) · ([\d.–]+)(?: \[([\d.–]+)\])?$', txt)
            if not m: msgs.append(f'k{k} {date} {mode}: cannot parse "{txt}"'); continue
            bad = []
            if len(rs) != cell['n']: bad.append(f"n {len(rs)} vs ×{cell['n']}")
            if rs and not _agree(m.group(1), [r['gpuPair'] for r in rs]): bad.append('GPU/pair')
            if rs and not _agree(m.group(2), [r['latePct'] for r in rs]): bad.append('late %')
            slow = [r['speed'] for r in rs if r['speed'] < 0.99]
            if m.group(3) and not (rs and _agree(m.group(3), [r['speed'] for r in rs])): bad.append('speed')
            if slow and not m.group(3): bad.append(f'speed {min(slow):.3f} < 0.99 but no bracket')
            if bad: msgs.append(f'k{k} {date} {mode}: MISMATCH ' + ', '.join(bad) + f' (Table 4 "{txt}")')
    probs = [m for m in msgs if 'not drawn, not compared' not in m]
    return [f'Table 3 check: {cells} cells compared, {len(probs)} problem(s), {len(msgs) - len(probs)} pre-reset row(s) skipped'] + msgs


# Layout (mm): 2 x 3 panels + legend strip = 178 x 93. Only the left column shows y numbers, so its panel is wider by
# the y margin and every plot area is PW wide. Right margin 4.5 = half of "512" + 2.4 (README, right margin rule).
F4_W, F4_L, F4_R, F4_PH = 178.0, 13.0, 4.5, 25.0   # 31 put the paper over 11.6 pp (12-01)
F4_PW = (F4_W - (F4_L + F4_R) - 2 * (1.0 + F4_R)) / 3
F4_LEG_H = 6.0


def fig4():
    panels, post, pre = fig4_rows()
    wb = Workbook(); wb.remove(wb.active)
    order = list(MODE_SYMBOL)
    for n, (tag, ttl, rows) in enumerate(panels):
        left = n % 3 == 0
        bottom_row = n >= 3
        W = (F4_L if left else 1.0) + F4_PW + F4_R
        top, bot = 5.5, (8.0 if bottom_row else 6.0)
        H = top + F4_PH + bot
        rows = sorted(rows, key=lambda r: (order.index(r['mode']), s53_table.power(r['state']), r['k'],
                                           r['intervalMs'], r['run']))
        ws = wb.create_sheet(f'd_fig4_{tag}')
        sheet_rows(ws, ['k plotted (E3 = 32)', 'mean frame interval ms', 'k (0 = E3)', 'mode', 'power', 'on time',
                        'late %', 'sim speed', 'GPU ms per pair (p50)', 'NPU ms (p50)', 'GPU clock MHz', 'sitting',
                        'run', 'job'],
                   [[max(r['k'], 32), round(r['intervalMs'], 4), r['k'], r['mode'], s53_table.power(r['state']),
                     'yes' if r['onTime'] else 'no', round(r['latePct'], 4), round(r['speed'], 4),
                     None if r['gpuPair'] is None else round(r['gpuPair'], 3),
                     None if r['npu'] is None else round(r['npu'], 3), r['clock'], r['sitting'], r['run'], r['job']]
                    for r in rows])
        ch = scatter(legend=None, chart_title=ttl, title_sz=PAPER['title'], title_left=True, title_x=(W - F4_PW - F4_R) / W)
        groups = []
        for i, r in enumerate(rows):
            key = (r['mode'], s53_table.power(r['state']))
            if not groups or groups[-1][0] != key: groups.append([key, i, i])
            groups[-1][2] = i
        for (mode, pw), a, b in groups:
            plugged = pw == 'plugged'
            c = lighter(MODE_COLOR[mode], 0.45) if plugged else MODE_COLOR[mode]
            block(ch, ws, 1, 2, a + 2, b + 2, MODE_LABEL[mode] + (' (plugged)' if plugged else ''), c,
                  MODE_SYMBOL[mode], dash='dash' if plugged else None,
                  hollow=[i - a for i in range(a, b + 1) if not rows[i]['onTime']])
        ref_line(ch, ws, 16, 32, 512, 1000 / 60, '16.7 ms (60 Hz)')
        style_axis(ch.x_axis, 'light loop k (log scale)' if bottom_row else None, min=32, max=512, log_base=2,
                   numfmt='[=32]"E3";0', **TICK)
        style_axis(ch.y_axis, 'mean frame interval (ms)' if left else None, min=10, max=60, major=10, grid=True,
                   line=False, numfmt='0', tick_labels=left, **TICK)
        cross_min(ch)
        plot_box(ch, W, H, left=W - F4_PW - F4_R, right=F4_R, top=top, bottom=bot)
        chart_page(wb, f'fig4_{tag}', ch, W, H)
    leg = [dict(label=MODE_LABEL[m], color=MODE_COLOR[m], symbol=MODE_SYMBOL[m]) for m in order]
    leg += [dict(label='plugged', color=lighter(GREY, 0.45), symbol='circle', dash='dash'),
            dict(label='not on time', color=GREY, symbol='circle', kind='points', hollow=True),
            dict(label='16.7 ms (60 Hz)', color=REF, kind='lines', dash='sysDot', line_pt=0.75)]
    plain_helvetica_legend(legend_chart(wb, 'fig4_legend', leg, F4_W, F4_LEG_H, sz=PAPER['legend']))
    check = check_table4(pre, post)
    L = ['Fig. 4 (§5.3): mean frame interval against the light loop k, per device and mode; built by tools/fig_xlsx.py,',
         'rendered by Excel (tools/fig_compose.sh). Loader: tools/s53_table.py collect() (definitions in its docstring).',
         'Filled marker = on time (late <= 1 % and sim speed >= 0.99); hollow = not on time. Plugged runs: lighter colour,',
         'dashed line. Dotted line = 16.7 ms (60 Hz). E3 (k = 0) is drawn at k = 32, the left edge of the log axis.',
         'Repeated launches at one k are separate points. The Fold 8 re-present control (CTRL, k256) is not drawn.',
         'POCO panels a, b (after the 2026-11-11 factory reset, on battery; pre-reset POCO runs are no longer drawn, option B',
         'of 2026-12-03): the launches behind Table 3 (tools/table4_boundary.py SITTINGS 11-25 + 11-29 P1, and N03 12-01),',
         'modes N60/SERIAL/ASYNC/ASYNC2 at k 64-256, plus the 2026-12-03 one-state SWEEP launches (k192 SERIAL; k512 native,',
         'SERIAL, ASYNC, ASYNC2; x3). The 11-25 N30 jobs are not drawn. Panel by the job\'s GPU clock state from its Perfetto',
         'trace (clock_vs_temp.py job_record, as Table 3): a = 740 MHz ceiling; b = 601 MHz ceiling, plus the one job whose ceiling fell from 740',
         'to 601 MHz for 46 % of it (2026-11-29T09-48-14Z/02-S2P2-E4-k192-r30p60-fgnet-async2, ASYNC2 2.0 % late).',
         'Not drawn (not in Table 4): 2026-11-29T10-08-48Z (fourth launch), 2026-11-29T10-15-44Z and 10-46-33Z (k32),',
         '2026-11-29T11-23-40Z (charger), 2026-11-25T03-xx (charger, E3 only).', ''] + check + ['', 'Run dirs per panel:']
    for tag, ttl, rows in panels:
        L.append(f'  fig4_{tag} ({ttl}): ' + ', '.join(sorted({r["run"] for r in rows})))
    L.append('Sheets: d_fig4_<p> = data of panel p (one series per mode and power state, rows in plot order);'
             ' fig4_<p> = figure sheet; fig4_legend = legend strip.')
    notes(wb, L)
    wb.save(os.path.join(OUT, 'fig4-breakeven.xlsx'))
    return check, panels


def fig5_jobs(run_dir):
    """Blend jobs (-fg SERIAL, -fg-async ASYNC) and re-present controls of one launch; FUSION (-fgnet) is left out.
    Power and mJ per submitted frame = tools/ks_reanalysis.py analyse() (time-integrated power, all frames: powerAllW,
    mJAll); late = callback intervals > 25 ms, as fig5_energy.jobs()."""
    pref = json.load(open(os.path.join(run_dir, 'run.json'))).get('fgPreference') or 'sustained'
    for j in sorted(os.listdir(run_dir)):
        f = os.path.join(run_dir, j, 'frames.csv')
        if not os.path.exists(f) or j.endswith('PRIMER') or j.endswith('-fgnet'): continue
        pipe = 'ASYNC' if j.endswith('-fg-async') else 'SERIAL' if j.endswith('-fg') else 'control' if j.endswith('-r30p60') else None
        if pipe is None: continue
        a = ks_reanalysis.analyse(os.path.join(run_dir, j))
        iv = [float(x['present_interval_ms']) for x in csv.DictReader(open(f))
              if x['phase'] == 'measure' and x['present_interval_ms']]
        yield pref, pipe, a['powerAllW'], a['mJAll'] / a['powerAllW'], sum(v > 25.0 for v in iv), len(iv), j


# ---------------------------------------------------------------- Fig. 5
F5_W, F5_H = 89.0, 51.0
F5_LEG_H = 15.0   # 12-04: legend = a full-width strip under the plot (3 x 3 entries); it was clipped in the right margin


def fig5():
    pts = [(os.path.basename(rd), pref, pipe, p, iv, late, n, st)
           for st, runs in (('first', FIG5_RUNS), ('repeat', FIG5_REPEAT))
           for rd in runs for pref, pipe, p, iv, late, n, _ in fig5_jobs(rd)]
    pipes = ('ASYNC', 'SERIAL', 'control')
    pts.sort(key=lambda x: (('sustained', 'lowpower').index(x[1]), pipes.index(x[2]), x[7] != 'first', x[0]))
    wb = Workbook(); wb.remove(wb.active)
    ws = wb.create_sheet('d_fig5')
    sheet_rows(ws, ['late % (> 25 ms)', 'mJ per submitted frame', 'launch', 'NPU preference', 'pipeline',
                    'mean power W', 'mean present interval ms', 'late intervals', 'intervals', 'set'],
               [[round(100 * late / n, 4), round(p * iv, 4), run, pref, pipe, p, iv, late, n, st]
                for run, pref, pipe, p, iv, late, n, st in pts])
    left, right, top, bot = 13.0, 4.0, 2.5, 8.0   # legend strip below the plot (fig_compose.sh), so the plot keeps the width
    YMIN, YMAX = 15, 50
    ch = scatter(legend=None)
    leg = []
    sym = {'ASYNC': 'circle', 'SERIAL': 'square', 'control': 'x'}
    for pref in ('sustained', 'lowpower'):
        for pipe in pipes:
            idx = [i for i, x in enumerate(pts) if x[1] == pref and x[2] == pipe]
            if not idx: continue
            lab = f"{'LOW_POWER' if pref == 'lowpower' else 'SUSTAINED'} {pipe}"
            c = MODE_COLOR[pref]
            if pipe == 'control':   # a line-drawn x has no fill: the repeat controls are drawn in a lighter colour instead
                for st, cc in (('first', c), ('repeat', lighter(c, 0.5))):
                    ii = [i for i in idx if pts[i][7] == st]
                    if ii: block(ch, ws, 1, 2, ii[0] + 2, ii[-1] + 2, lab + ('' if st == 'first' else ' (repeat)'), cc,
                                 sym[pipe], kind='points')
            else:
                block(ch, ws, 1, 2, idx[0] + 2, idx[-1] + 2, lab, c, sym[pipe], kind='points',
                      hollow=[i - idx[0] for i in idx if pts[i][7] == 'repeat'])
            leg.append(dict(label=lab, color=c, symbol=sym[pipe], kind='points'))
    # on-time limit: a dashed vertical line at 1 % late
    col = 12
    ws.cell(1, col, 'on-time limit x'); ws.cell(1, col + 1, 'on-time limit')
    ws.cell(2, col, 1.0); ws.cell(2, col + 1, YMIN); ws.cell(3, col, 1.0); ws.cell(3, col + 1, YMAX)
    add_xy_series(ch, ws, col, col + 1, 1, 3, 0, kind='lines', color=REF, dash='dash', line_pt=0.75)
    style_axis(ch.x_axis, 'late callback intervals (%, > 25 ms)', min=0, max=3.5, major=0.5, numfmt='0.0', **TICK)
    style_axis(ch.y_axis, 'mJ per submitted frame', min=YMIN, max=YMAX, major=5, grid=True, line=False, numfmt='0', **TICK)
    cross_min(ch)
    plot_box(ch, F5_W, F5_H, left=left, right=right, top=top, bottom=bot)
    chart_page(wb, 'fig5_a', ch, F5_W, F5_H)
    leg += [dict(label='filled: first set', color=GREY, symbol='circle', kind='points'),
            dict(label='hollow: repeat set', color=GREY, symbol='circle', kind='points', hollow=True),
            dict(label='on-time limit (1 %)', color=REF, kind='lines', dash='dash', line_pt=0.75)]
    lw = legend_chart(wb, 'fig5_legend', leg, F5_W, F5_LEG_H, sz=PAPER['legend'])   # 9 entries in 3 rows of 3
    for se, e in zip(lw._charts[0].series, leg):     # the kit fills every marker: line-drawn x needs a line
        if e.get('symbol') == 'x':
            se.marker.graphicalProperties = GraphicalProperties(noFill=True, ln=LineProperties(
                solidFill=e['color'], w=int(0.9 * EMU_PT)))
    plain_helvetica_legend(lw)
    notes(wb, ['Fig. 6 (§6.1; fig5-energy): energy per submitted frame against late callback intervals, every blend v1 job and',
               're-present control of the W2 (SUSTAINED + burst) and W3 (LOW_POWER) launches of 2026-12-03 (POCO X6 Pro after',
               'its reset, battery, 120 Hz panel). Filled = the first (primary) set, hollow = the repeat set (sensitivity check,',
               'decision A 12-04); repeat controls (x has no fill) are drawn in a lighter colour. FUSION (-fgnet) jobs left out.',
               'Loader: fig5_jobs() in tools/fig_xlsx.py; power and mJ = tools/ks_reanalysis.py analyse() (time-integrated power,',
               'all frames: powerAllW, mJAll = powerAllW x mean interval); late = callback intervals > 25 ms.',
               'Colour = NPU preference (SUSTAINED = default operating point, amber; LOW_POWER = magenta, the LP colour of',
               'Fig. S1); symbol = pipeline (circle ASYNC, square SERIAL, x = re-present control). Dashed vertical line = the',
               'on-time limit of §4 (1 % late).',
               'First set (results/android/NeonSwarmResults): ' + ', '.join(os.path.basename(r) for r in FIG5_RUNS),
               'Repeat set: ' + ', '.join(os.path.basename(r) for r in FIG5_REPEAT),
               'Sheets: d_fig5 = data; fig5_a = figure sheet; fig5_legend = legend strip set under the plot by compose.'])
    wb.save(os.path.join(OUT, 'fig5-energy.xlsx'))


# ---------------------------------------------------------------- Fig. 6 (supplement Fig. S1)
F6_W, F6_L, F6_R = 89.0, 13.0, 4.0
F6_PANELS = [('k', 21.0, 2.0, 2.0), ('power', 34.0, 2.0, 2.0), ('interval', 41.0, 2.0, 8.0)]   # name, H, top, bottom
F6_LEG_H = 11.0   # 12-04: two legend rows; at 8 mm the top row's text was cut at the top edge
F6_STYLE = {'N60': (BLUE, None), 'FG-ASYNC': (AMBER, None), 'FG-ASYNC2': (GREEN, None), 'FG-ASYNC-LP': (MAGENTA, None),
            'FG-ASYNC2-LP': (GREEN, 'dash')}


def fig6():
    sess = [(os.path.basename(rd),) + tuple(fig6_sessions.load(rd)) for rd in FIG6_RUNS]
    bins = sorted(set().union(*[set(k) | set(pw) | set(iv) for _, _, k, pw, iv in sess]))
    sched = sess[0][2]
    modes = [m for _, m, _, _, _ in sess]
    B = fig6_sessions.BIN_S
    wb = Workbook(); wb.remove(wb.active)
    ws = wb.create_sheet('d_fig6')
    head = ['sim time min (bin centre)', 'bin', 'k'] + [f'{m} power W' for m in modes] + [f'{m} interval ms' for m in modes]
    data = []
    for b in bins:
        row = [round((b + 0.5) * B / 60, 4), b, sched.get(b)]
        row += [round(pw[b][0] / pw[b][1], 4) if b in pw and pw[b][1] > 0 else None for _, _, _, pw, _ in sess]
        row += [round(statistics.fmean(iv[b]), 4) if b in iv else None for _, _, _, _, iv in sess]
        data.append(row)
    sheet_rows(ws, head, data)
    r1 = ws.max_row
    wk = wb.create_sheet('d_fig6_k')         # the content level as steps (two points per 10-s bin)
    steps = []
    for b in sorted(sched):
        for t in (b * B / 60, (b + 1) * B / 60):
            steps.append([round(t, 4), sched[b], sched[b] if sched[b] >= 192 else None])
    sheet_rows(wk, ['sim time min', 'k', 'k >= 192 (no mode on time)'], steps)
    xmax = round(max(sched) + 1) * B / 60
    for n, (name, H, top, bot) in enumerate(F6_PANELS):
        last = n == len(F6_PANELS) - 1
        ch = scatter(legend=None)
        if name == 'k':
            add_xy_series(ch, wk, 1, 2, 1, wk.max_row, 0, kind='lines', color='000000', line_pt=1.0)
            add_xy_series(ch, wk, 1, 3, 1, wk.max_row, 0, kind='lines', color=RED, line_pt=2.25)
            ch.display_blanks = 'gap'
            style_axis(ch.y_axis, 'k', min=0, max=256, major=64, grid=True, line=False, numfmt='0', **TICK)
        else:
            ch.display_blanks = 'span'                   # matplotlib joined the bins that have a reading
            for j, (run, m, _, _, _) in enumerate(sess):
                c, dash = F6_STYLE[m]
                faded = name == 'power' and run == FIG6_NO_POWER
                col = 4 + j if name == 'power' else 4 + len(sess) + j
                add_xy_series(ch, ws, 1, col, 1, r1, 0, kind='lines', color=lighter(c, 0.55) if faded else c,
                              dash=dash, line_pt=1.0)
            if name == 'power':
                style_axis(ch.y_axis, 'device power (W)', min=1, max=5, major=1, grid=True, line=False, numfmt='0',
                           **TICK)
            else:
                ref_line(ch, ws, 4 + 2 * len(sess) + 1, 0, xmax, 1000 / 60, '16.7 ms (60 Hz)')
                style_axis(ch.y_axis, 'frame interval (ms)', min=15, max=45, major=10, grid=True, line=False,
                           numfmt='0', **TICK)
        style_axis(ch.x_axis, 'simulation time (min)' if last else None, min=0, max=xmax, major=5, numfmt='0',
                   tick_labels=last, **TICK)
        cross_min(ch)
        plot_box(ch, F6_W, H, left=F6_L, right=F6_R, top=top, bottom=bot)
        chart_page(wb, f'fig6_{name}', ch, F6_W, H)
    leg = [dict(label=m, color=F6_STYLE[m][0], kind='lines', dash=F6_STYLE[m][1], line_pt=1.0) for m in modes]
    lw6 = legend_chart(wb, 'fig6_legend', leg, F6_W, F6_LEG_H, sz=PAPER['legend'])
    # top margin: the legend box starts 1.5 mm below the strip's top edge (text of the top row was cut there)
    lw6._charts[0].legend.layout = Layout(manualLayout=ManualLayout(x=0.0, y=1.5 / F6_LEG_H, w=1.0, h=1 - 1.5 / F6_LEG_H,
                                                                    xMode='edge', yMode='edge'))
    plain_helvetica_legend(lw6)
    notes(wb, ['Fig. S1 (§6.2, file fig6-sessions): the POCO\'s five post-reset fixed-mode sessions under the k cycle, POCO X6 Pro',
               'on battery, on two days: 2026-11-29 (N60, FG-ASYNC2 SUSTAINED; GPU at ~601 MHz) and 2026-12-03/04 (FG-ASYNC',
               'SUSTAINED, FG-ASYNC and FG-ASYNC2 LOW_POWER; GPU 740 MHz p50): content level k (red = k >= 192), whole-device',
               'power and mean frame interval per 10 s of simulation time. Loader: tools/fig6_sessions.py load(); built by',
               'tools/fig_xlsx.py. Power = time integral of the logged power per bin (sample and hold), frames in units rejected',
               'by the per-unit E1 burst test left out (energy_rule --units: 1 of 26 units in FG-ASYNC SUSTAINED and FG-ASYNC2',
               'LOW_POWER); no session is dropped by E2.',
               'Interval = mean present_interval_ms per bin; dotted line = 16.7 ms (60 Hz). Empty cell = no reading.',
               'Sessions (results/android/NeonSwarmResults): ' + ', '.join(f'{m} = {r}' for r, m, _, _, _ in sess),
               'Sheets: d_fig6 = bins; d_fig6_k = k steps; fig6_k / fig6_power / fig6_interval = figure sheets;',
               'fig6_legend = legend strip.'])
    wb.save(os.path.join(OUT, 'fig6-sessions.xlsx'))


if __name__ == '__main__':
    check, _ = fig4(); fig5(); fig6()
    print('\n'.join(check))
    print('wrote docs/figures/fig4-breakeven.xlsx, fig5-energy.xlsx, fig6-sessions.xlsx (render: tools/fig_compose.sh)')
