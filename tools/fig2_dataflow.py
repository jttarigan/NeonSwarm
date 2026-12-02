#!/usr/bin/env python3
"""Fig. 2 — the interpolator's data flow and its GPU / NPU split (docs/paper-draft-s3-s4.md §3.2, §3.3).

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

d = Diagram(6.5, 2.2)
M, X0 = 1.5, 16.0                                     # margin; lane labels sit left of X0
gpu = [SCENE, PREP, PACK, COMP]
sizes = [d.size(*b) for b in gpu]
hg = max(h for _, h in sizes)
wn, hn = d.size(*CORE)
_, hf = d.measure(FOOT, d.bfs)
_, hk = d.measure(K1_LAB, d.bfs)
MID = 36.0                                            # lane gap: k-1 elbow + its label, separator, input label
H = M + hf + 8 + hn + MID + hg + M
d.fig.set_size_inches(6.5, H / 72); d.H = H; d.ax.set_ylim(0, H)

# GPU lane: four fitted boxes, equal gaps across the width
gap = (d.W - M - X0 - sum(w for w, _ in sizes)) / 3
yg = H - M - hg
x, B = X0, []
for (t, body), (w, _) in zip(gpu, sizes):
    B.append(d.box(x, yg, t, body, fc=GPU, tc="white", h=hg))
    x += w + gap
scene, prep, pack, comp = B
d.arrow((scene["x1"], scene["cy"]), (prep["x0"], prep["cy"]))
d.arrow((prep["x1"], prep["cy"]), (pack["x0"], pack["cy"]))

# NPU lane: fitted core, right edge leaves room for the output label before compose's input line
wo, ho = d.measure(OUT_LAB, d.bfs, spacing=1.1)
yn = M + hf + 8
xn1 = comp["cx"] - wo - 10
xn0 = min(xn1 - wn, pack["cx"] - 40)
core = d.box(xn0, yn, *CORE, fc=NPU, tc="white", w=max(wn, xn1 - xn0))

# lane labels and separator
y_sep = (yg + core["y1"]) / 2
d.text(6, (yg + H - M) / 2, "GPU", fs=7, color=LANE, rotation=90)
d.text(6, core["cy"], "NPU", fs=7, color=LANE, rotation=90)
d.ax.plot([X0, d.W - M], [y_sep, y_sep], color="#bbbbbb", lw=0.5, ls=(0, (3, 3)), zorder=0)

# frame k-1: dashed elbow from prep's bottom into pack's bottom, label under it
ye = yg - 8
xs, xe = prep["cx"] + 18, pack["x0"] + 14
d.line([xs, xs], [yg, ye], ls=(0, (2, 2)))
d.line([xs, xe], [ye, ye], ls=(0, (2, 2)))
d.arrow((xe, ye), (xe, yg), ls=(0, (2, 2)))
d.text((xs + xe) / 2 - 6, ye - 2.5, K1_LAB, va="top")

# pack -> NPU input, NPU output -> compose
d.arrow((pack["cx"], yg), (pack["cx"], core["y1"]))
d.text(pack["cx"] + 4, y_sep - 1.5, IN_LAB, ha="left", va="top")
d.line([core["x1"], comp["cx"]], [core["cy"], core["cy"]])
d.arrow((comp["cx"], core["cy"]), (comp["cx"], yg))
d.text((core["x1"] + comp["cx"]) / 2, core["cy"] + 2.5, OUT_LAB, va="bottom", linespacing=1.1)
d.text(X0, M, FOOT, ha="left", va="bottom", color=LANE)
# 12-02 (the author): Fig. 2 = (top) this data flow, (bottom) the engine planes of one test frame
# (docs/figures/fig2b-planes.pdf from tools/fig_fg_strip.py), stacked by the excel_charts compose tool (vector kept)
TOP = OUT.replace(".pdf", "a.pdf")
d.save(TOP)
BOTTOM = os.path.join(ROOT, "docs", "figures", "fig2b-planes.pdf")
K = os.path.expanduser("~/Project/tools/excel_charts")
import subprocess  # noqa: E402
subprocess.run([os.path.join(K, "compose"), OUT, "1", "0", "1", TOP, BOTTOM], check=True, stdout=subprocess.DEVNULL)
subprocess.run([os.path.join(K, "pdf2png"), OUT, OUT.replace(".pdf", ".png"), "600"], check=True, stdout=subprocess.DEVNULL)
print("wrote", OUT, "(data flow over engine planes) + 600 dpi PNG")
