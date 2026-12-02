#!/bin/bash
# Render Figs. 4, 5 and S1 (fig6-sessions) with Excel and lay out their panels (lab notes "Figures by Excel").
#   tools/fig_compose.sh            # after: python3 tools/fig_xlsx.py
# Excel draws every chart (render.py); compose/pdf2png only place and rasterise Excel's PDFs.
# BEFORE RUNNING: an Excel turn from Main, and tell the author: "Excel renders 18 charts in the background, ~1-2 min;
# the clipboard is borrowed and restored". render.py refuses if Excel is already running (it could be the author's).
# Afterwards look at every PNG (legend wrapping, clipped labels, overlay offsets, values vs the d_ sheets).
set -euo pipefail
K="$HOME/Project/tools/excel_charts"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FIG="$ROOT/docs/figures"
R="$FIG/excel_render"                    # per-panel PDFs/PNGs from Excel (intermediate)

render() {   # render <workbook stem>: every figure sheet -> $R/<stem>/<sheet>.pdf + .png; stop unless all rendered
    mkdir -p "$R/$1"
    python3 "$K/render.py" "$FIG/$1.xlsx" "$R/$1" | tee "$R/$1/render.log"
    awk '/^rendered /{split($2, a, "/"); ok = (a[1] == a[2] && a[1] > 0)} END {exit !ok}' "$R/$1/render.log" || { echo "render of $1 incomplete" >&2; exit 1; }
}
render fig4-breakeven
render fig5-energy
render fig6-sessions

# Fig. 4: 2 x 3 panels at their own sizes (left column wider by the y axis, plot areas equal), legend strip on top.
P="$R/fig4-breakeven"
"$K/compose" "$P/grid.pdf" 3 0 0 "$P/fig4_a.pdf" "$P/fig4_b.pdf" "$P/fig4_c.pdf" \
                                  "$P/fig4_d.pdf" "$P/fig4_e.pdf" "$P/fig4_f.pdf"
"$K/compose" "$FIG/fig4-breakeven.pdf" 1 0 0 "$P/fig4_legend.pdf" "$P/grid.pdf"          # ~178 x 93 mm
"$K/pdf2png" "$FIG/fig4-breakeven.pdf" "$FIG/fig4-breakeven.png" 600

# Fig. 5: one panel 89 x 51 mm; legend in the panel's 37 mm right margin, beside the plot (12-02 the author: it hid points).
P="$R/fig5-energy"
"$K/compose" "$FIG/fig5-energy.pdf" 1 0 0 "$P/fig5_a.pdf" +53,12:"$P/fig5_legend.pdf"
"$K/pdf2png" "$FIG/fig5-energy.pdf" "$FIG/fig5-energy.png" 600

# Fig. S1 (file fig6-sessions): legend strip + three stacked panels sharing the time axis, 89 x 104 mm.
P="$R/fig6-sessions"
"$K/compose" "$FIG/fig6-sessions.pdf" 1 0 0 "$P/fig6_legend.pdf" "$P/fig6_k.pdf" "$P/fig6_power.pdf" \
                                            "$P/fig6_interval.pdf"
"$K/pdf2png" "$FIG/fig6-sessions.pdf" "$FIG/fig6-sessions.png" 600
echo "done: docs/figures/fig4-breakeven, fig5-energy, fig6-sessions (.pdf + .png); now look at every PNG"
