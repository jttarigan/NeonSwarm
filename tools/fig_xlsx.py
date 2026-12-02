#!/usr/bin/env python3
"""Render-ready Excel workbooks for the data figures (lab notes "Figures by Excel", the author 2026-11-18): the plotted data
plus one native Excel chart per panel, styled with the lab kit (~/Project/tools/excel_charts: Numbers palette and
fonts, paper text sizes, horizontal gridlines only, round markers, decimal points) at the final printed size.

  tools/fig_xlsx.py            # writes docs/figures/fig4-breakeven.xlsx, fig5-energy.xlsx, fig6-sessions.xlsx

This script only fills workbooks (openpyxl). Excel draws every chart: render and compose with tools/fig_compose.sh
(needs an Excel turn from Main). Sheets: d_<panel> = data, <fig>_<panel> = figure sheet (one chart, printed size),
<fig>_legend = legend-only chart laid on by compose, Notes = sources and every run dir per panel.

Data come from the figure scripts' own loaders: s53_table.collect (Fig. 4; the post-reset POCO panels use the run
lists of tools/table4_boundary.py, i.e. the launches behind Table 4), fig5_energy.jobs (Fig. 5), fig6_sessions.load
(Fig. S1). Fig. 4's post-reset points are checked against Table 4 in docs/paper-draft-s5.md (read only); the check is
printed and written to the Notes sheet. Colours: one per mode in every figure (MODE_COLOR)."""
import copy, os, re, statistics, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.expanduser('~/Project/tools/excel_charts'))
from openpyxl import Workbook
from openpyxl.chart.marker import DataPoint, Marker
from openpyxl.chart.series import SeriesLabel
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.drawing.line import LineProperties
from openpyxl.drawing.text import Font as DFont
from openpyxl.styles import Font
from numbers_style import (EMU_PT, MUTED, PALETTE, PAPER, add_xy_series, chart_page, legend_chart, lighter, plot_box,
                           scatter, style_axis)
import fig5_energy, fig6_sessions, s53_table, table4_boundary as t4
from clock_vs_temp import Traces, job_record

ROOT = os.path.dirname(HERE)
AND = os.path.join(ROOT, 'results', 'android', 'NeonSwarmResults')
IOS = os.path.join(ROOT, 'results', 'ios', 'NeonSwarmResults')
OUT = os.path.join(ROOT, 'docs', 'figures')
S5 = os.path.join(ROOT, 'docs', 'paper-draft-s5.md')
FIG4_RUNS = ([os.path.join(AND, r) for r in ('2026-10-18T17-15-01Z', '2026-10-20T06-30-18Z', '2026-10-20T12-57-28Z',
              '2026-10-20T13-43-19Z', '2026-10-21T08-42-33Z', '2026-10-25T08-00-43Z', '2026-10-25T08-04-03Z',
              '2026-10-25T08-07-23Z', '2026-10-25T08-10-55Z')]
             + [os.path.join(IOS, r) for r in ('2026-10-18T17-11-22', '2026-10-20T14-22-59', '2026-10-21T06-40-52')])
# Post-reset POCO boundary cells = Table 4's launches (tools/table4_boundary.py): 11-25 x3, 11-29 P1 x3, 12-01 N03 x6.
FIG4_POST = [(lab, runs) for lab, runs in t4.SITTINGS[1:]] + [t4.N03]
FIG4_POST_MODES = ('N60', 'FG-SERIAL', 'FG-ASYNC', 'FG-ASYNC2')     # Table 4's columns (N30 jobs of 11-25 not plotted)
FIG5_RUNS = [os.path.join(AND, r) for r in ('2026-10-04T17-58-46Z', '2026-10-16T06-05-26Z', '2026-10-16T06-19-34Z',
                                            '2026-10-04T17-54-11Z', '2026-10-04T18-03-48Z', '2026-10-16T06-10-20Z')]
FIG6_RUNS = [os.path.join(AND, r) for r in ('2026-10-24T13-44-57Z', '2026-10-24T14-14-08Z', '2026-10-24T14-46-45Z',
                                            '2026-10-24T15-38-00Z')]
FIG6_NO_POWER = '2026-10-24T15-38-00Z'     # ASYNC2-LP session energy dropped by E2 (§7), drawn faded in Fig. S1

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
    for lab, runs in FIG4_POST:
        for r in s53_table.collect([os.path.join(AND, x) for x in runs]):
            if r['mode'] not in FIG4_POST_MODES or r['k'] not in (64, 128, 192, 256): continue
            r['clock'] = clock_state(job_record(os.path.join(AND, r['run']), r['job'], traces))
            r['sitting'] = lab
            post.append(r)
    for r in pre:
        r['clock'] = f"p50 {r['clockMHz']}" if r.get('clockMHz') else '–'
        r['sitting'] = r['run'][:10]
    panels = [('a', 'POCO X6 Pro before reset', [r for r in pre if r['device'] == 'Poco X6 Pro']),
              ('b', 'POCO after reset, 740 MHz', [r for r in post if r['clock'] == '740']),
              ('c', 'POCO after reset, 601 MHz', [r for r in post if r['clock'] != '740']),
              ('d', 'iPhone 12', [r for r in pre if r['device'] == 'iPhone 12']),
              ('e', 'iPhone 17 Pro Max', [r for r in pre if r['device'] == 'iPhone 17 Pro Max']),
              ('f', 'Galaxy Z Fold 8', [r for r in pre if r['device'] == 'Galaxy Z Fold 8'])]
    return panels, post, pre


def parse_table4():
    """Table 4 of docs/paper-draft-s5.md: {(k, date label): {'n': n, mode: cell text}} (read only)."""
    txt = open(S5).read()
    i = txt.find('**Table 4')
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
    if tab is None: return ['Table 4 not found in docs/paper-draft-s5.md: no check']
    runs_of = {'10-25': t4.SITTINGS[0][1], '11-25': t4.SITTINGS[1][1], '11-29': t4.SITTINGS[2][1], '12-01': t4.N03[1]}
    rows = pre + post
    msgs, cells = [], 0
    for (k, date), cell in sorted(tab.items()):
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
    return [f'Table 4 check: {cells} cells compared, {len(msgs)} problem(s)'] + msgs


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
         'Panels b, c (after the 2026-11-11 factory reset, on battery): the launches behind Table 4 (tools/table4_boundary.py',
         'SITTINGS 11-25 + 11-29 P1, and N03 12-01), modes N60/SERIAL/ASYNC/ASYNC2 at k 64-256 (Table 4\'s columns; the',
         '11-25 N30 jobs are not drawn). Panel by the job\'s GPU clock state from its Perfetto trace (clock_vs_temp.py',
         'job_record, as Table 4): b = 740 MHz ceiling; c = 601 MHz ceiling, plus the one job whose ceiling fell from 740',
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


# ---------------------------------------------------------------- Fig. 5
F5_W, F5_H = 89.0, 51.0
F5_LEG_W = 36.0   # legend width; the panel's right margin holds it (compose overlay at x = F5_W - F5_LEG_W)


def fig5():
    pts = [(os.path.basename(rd), pref, pipe, p, iv, late, n)
           for rd in FIG5_RUNS for pref, pipe, p, iv, late, n in fig5_energy.jobs(rd)]
    pipes = ('ASYNC', 'SERIAL', 'control')
    pts.sort(key=lambda x: (('sustained', 'lowpower').index(x[1]), pipes.index(x[2]), x[0]))
    wb = Workbook(); wb.remove(wb.active)
    ws = wb.create_sheet('d_fig5')
    sheet_rows(ws, ['late % (> 25 ms)', 'mJ per submitted frame', 'launch', 'NPU preference', 'pipeline',
                    'mean power W', 'mean present interval ms', 'late intervals', 'intervals'],
               [[round(100 * late / n, 4), round(p * iv, 4), run, pref, pipe, p, iv, late, n]
                for run, pref, pipe, p, iv, late, n in pts])
    left, right, top, bot = 13.0, F5_LEG_W + 1.0, 2.5, 8.0   # 12-02 the author: legend right of the plot, not on it
    ch = scatter(legend=None)
    leg = []
    sym = {'ASYNC': 'circle', 'SERIAL': 'square', 'control': 'x'}
    for pref in ('sustained', 'lowpower'):
        for pipe in pipes:
            idx = [i + 2 for i, x in enumerate(pts) if x[1] == pref and x[2] == pipe]
            if not idx: continue
            lab = f"{'LOW_POWER' if pref == 'lowpower' else 'SUSTAINED'} {pipe}"
            block(ch, ws, 1, 2, idx[0], idx[-1], lab, MODE_COLOR[pref], sym[pipe], kind='points')
            leg.append(dict(label=lab, color=MODE_COLOR[pref], symbol=sym[pipe], kind='points'))
    style_axis(ch.x_axis, 'late callback intervals (%, > 25 ms)', min=-5, max=45, major=5, numfmt='0;;0', **TICK)
    style_axis(ch.y_axis, 'mJ per submitted frame', min=0, max=50, major=10, grid=True, line=False, numfmt='0', **TICK)
    cross_min(ch)
    plot_box(ch, F5_W, F5_H, left=left, right=right, top=top, bottom=bot)
    chart_page(wb, 'fig5_a', ch, F5_W, F5_H)
    lw = legend_chart(wb, 'fig5_legend', leg, F5_LEG_W, 21.0, sz=PAPER['legend'])   # 28 mm squeezed the labels
    for se, e in zip(lw._charts[0].series, leg):     # the kit fills every marker: line-drawn x needs a line
        if e['symbol'] == 'x':
            se.marker.graphicalProperties = GraphicalProperties(noFill=True, ln=LineProperties(
                solidFill=e['color'], w=int(0.9 * EMU_PT)))
    plain_helvetica_legend(lw)
    notes(wb, ['Fig. 6 (§6.3; fig5-energy): energy per submitted frame against late callback intervals, every job of the six blend v1 launches',
               '(POCO X6 Pro, battery). Loader: tools/fig5_energy.py jobs(); built by tools/fig_xlsx.py, rendered by Excel.',
               'mJ = mean whole-device power x mean present interval (summary.json); late = callback intervals > 25 ms.',
               'Colour = NPU preference (SUSTAINED = default operating point, amber; LOW_POWER = magenta, the LP colour of',
               'Fig. S1); symbol = pipeline (circle ASYNC, square SERIAL, x = re-present control).',
               'x axis from -5 so the 0 % points sit clear of the axis; negative tick labels are hidden by the number format.',
               'Run dirs (results/android/NeonSwarmResults): ' + ', '.join(os.path.basename(r) for r in FIG5_RUNS),
               'Sheets: d_fig5 = data; fig5_a = figure sheet; fig5_legend = legend laid in the right margin by compose.'])
    wb.save(os.path.join(OUT, 'fig5-energy.xlsx'))


# ---------------------------------------------------------------- Fig. 6 (supplement Fig. S1)
F6_W, F6_L, F6_R = 89.0, 13.0, 4.0
F6_PANELS = [('k', 21.0, 2.0, 2.0), ('power', 34.0, 2.0, 2.0), ('interval', 41.0, 2.0, 8.0)]   # name, H, top, bottom
F6_LEG_H = 8.0
F6_STYLE = {'N60': (BLUE, None), 'FG-ASYNC': (AMBER, None), 'FG-ASYNC-LP': (MAGENTA, None),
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
    plain_helvetica_legend(legend_chart(wb, 'fig6_legend', leg, F6_W, F6_LEG_H, sz=PAPER['legend']))
    notes(wb, ['Fig. S1 (§7, file fig6-sessions): the POCO\'s four fixed-mode sessions under the k cycle, POCO X6 Pro on',
               'battery, 2026-10-24: content level k (red = k >= 192, no mode on time), whole-device power and mean frame',
               'interval per 10 s of simulation time. Loader: tools/fig6_sessions.py load(); built by tools/fig_xlsx.py.',
               'Power = time integral of the logged power per bin (sample and hold), frames in units rejected by the per-unit',
               'E1 burst test left out; the FG-ASYNC2-LP session energy is dropped by E2 (its power line is drawn faded).',
               'Interval = mean present_interval_ms per bin; dotted line = 16.7 ms (60 Hz). Empty cell = no reading.',
               'Sessions (results/android/NeonSwarmResults): ' + ', '.join(f'{m} = {r}' for r, m, _, _, _ in sess),
               'Sheets: d_fig6 = bins; d_fig6_k = k steps; fig6_k / fig6_power / fig6_interval = figure sheets;',
               'fig6_legend = legend strip.'])
    wb.save(os.path.join(OUT, 'fig6-sessions.xlsx'))


if __name__ == '__main__':
    check, _ = fig4(); fig5(); fig6()
    print('\n'.join(check))
    print('wrote docs/figures/fig4-breakeven.xlsx, fig5-energy.xlsx, fig6-sessions.xlsx (render: tools/fig_compose.sh)')
