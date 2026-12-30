#!/usr/bin/env python3
"""Fig. 2 — the interpolator's data flow and its GPU / NPU split (the study text (s3-s4, not released) §3.2, §3.3).

Boxes follow the pass structure in docs/ARCHITECTURE.md "Frame generation — the trained interpolator";
output docs/figures/fig2-dataflow.pdf (+ 600 dpi PNG) for the docx build.
12-02: every box is fitted to its text (tools/diagram_box.py); spare width goes into the gaps, not the boxes.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from diagram_box import Diagram, INK  # noqa: E402

GPU, NPU, LANE = "#2a78d6", "#eb6834", "#555555"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "figures", "fig2-dataflow.pdf")

SCENE = ("scene pass, frame k", "colour + auxiliary targets:\nmotion (px / sim tick), age,\nclass, remaining lifetime")
PREP = ("prep", "frame as presented (8-bit)\n+ planes: motion, masks\n(born, dying, particle, solid)")
PACK = ("pack", "warp frames k−1, k + planes\nto the middle tick;\nspace-to-depth ×4")
COMP = ("compose", "clamp(σ(m)·w0 + (1−σ(m))·w1\n+ residual, 0, 1)\n→ present gen(k−1, k)")
CORE = ("fusion core (convolution-only)", "1×1 → 5 × (3×3 + residual) → 1×1, width 32\n58.6 k parameters, 3.36 GMAC at 720p")
IN_LAB = "input: 20 planes (f0, f1, w0, w1, masks)"
OUT_LAB = "output: 4 planes\n(m, residual RGB)"
K1_LAB = "frame k−1 (prepared one slot earlier)"
FOOT = ("Shared buffers, no copy: IOSurface-backed MLMultiArray (iOS); "
        "AHardwareBuffer as ANeuralNetworksMemory + VkBuffer (Android).")

# 12-02 (the author): one column wide. GPU rows snake: scene -> prep (top), pack -> core (NPU) -> compose (bottom row)
IN_W = 3.4
d = Diagram(IN_W, 3.0, title_fs=6.8, body_fs=5.8, padx=4.5)
M, X0 = 1.5, 14.0
FOOT = ("Shared buffers, no copy: IOSurface-backed MLMultiArray (iOS);\n"
        "AHardwareBuffer as ANeuralNetworksMemory + VkBuffer (Android).")
wl = max(d.size(*SCENE)[0], d.size(*COMP)[0]); wr = max(d.size(*PREP)[0], d.size(*PACK)[0])
h1 = max(d.size(*SCENE)[1], d.size(*PREP)[1]); h2 = max(d.size(*PACK)[1], d.size(*COMP)[1])
_, hn = d.size(*CORE)
_, hf = d.measure(FOOT, d.bfs)
G1, G2 = 24.0, 30.0                                   # row gaps: prep -> pack (k-1 label), GPU -> NPU (plane labels)
H = M + hf + 7 + hn + G2 + h2 + G1 + h1 + M
d.fig.set_size_inches(IN_W, H / 72); d.H = H; d.ax.set_ylim(0, H)
xl, xr = X0, d.W - M - wr
y1 = H - M - h1; y2 = y1 - G1 - h2; yn = M + hf + 7
assert xr - (xl + wl) > 8, (xl, wl, xr)
scene = d.box(xl, y1, *SCENE, fc=GPU, tc="white", w=wl, h=h1)
prep = d.box(xr, y1, *PREP, fc=GPU, tc="white", w=wr, h=h1)
comp = d.box(xl, y2, *COMP, fc=GPU, tc="white", w=wl, h=h2)
pack = d.box(xr, y2, *PACK, fc=GPU, tc="white", w=wr, h=h2)
core = d.box(X0, yn, *CORE, fc=NPU, tc="white", w=d.W - M - X0)
d.arrow((scene["x1"], scene["cy"]), (prep["x0"], prep["cy"]))
d.arrow((prep["cx"] + 16, y1), (prep["cx"] + 16, pack["y1"]))
d.arrow((prep["cx"] - 6, y1), (prep["cx"] - 6, pack["y1"]), ls=(0, (2, 2)))
d.text(prep["cx"] - 10, (y1 + pack["y1"]) / 2, "frame k−1 (prepared\none slot earlier)", ha="right", linespacing=1.1)
d.text(prep["cx"] + 20, (y1 + pack["y1"]) / 2, "frame k", ha="left")
d.arrow((pack["cx"], y2), (pack["cx"], core["y1"]))
d.arrow((comp["cx"], core["y1"]), (comp["cx"], y2))
y_sep = (y2 + core["y1"]) / 2
d.ax.plot([X0, d.W - M], [y_sep, y_sep], color="#bbbbbb", lw=0.5, ls=(0, (3, 3)), zorder=0)
bb = dict(facecolor="white", edgecolor="none", pad=0.6)
d.text(pack["cx"] - 4, y_sep, "input: 20 planes\n(f0, f1, w0, w1, masks)", ha="right", linespacing=1.1, bbox=bb)
d.text(comp["cx"] - 4, y_sep, "output: 4 planes\n(m, residual RGB)", ha="right", linespacing=1.1, bbox=bb)
d.text(5, (y2 + H - M) / 2, "GPU", fs=7, color=LANE, rotation=90)
d.text(5, core["cy"], "NPU", fs=7, color=LANE, rotation=90)
d.text(X0, M, FOOT, ha="left", va="bottom", color=LANE, linespacing=1.15)
# 12-02 (the author): Fig. 2 = (top) this data flow, (bottom) the engine planes of one test frame
# (docs/figures/fig2b-planes.pdf from tools/fig_fg_strip.py), stacked by the excel_charts compose tool (vector kept)
TOP = OUT.replace(".pdf", "a.pdf")
d.save(TOP)
BOTTOM = os.path.join(ROOT, "docs", "figures", "fig2b-planes.pdf")
K = os.environ.get("EXCEL_CHARTS", "excel_charts")
import subprocess  # noqa: E402
if not os.path.exists(os.path.join(K, "compose")): sys.exit(f"ERROR: wrote {TOP} only; stacking it on {BOTTOM} needs the charting helper (EXCEL_CHARTS)")
subprocess.run([os.path.join(K, "compose"), OUT, "1", "0", "1", TOP, BOTTOM], check=True, stdout=subprocess.DEVNULL)
subprocess.run([os.path.join(K, "pdf2png"), OUT, OUT.replace(".pdf", ".png"), "600"], check=True, stdout=subprocess.DEVNULL)
print("wrote", OUT, "(data flow over engine planes) + 600 dpi PNG")
