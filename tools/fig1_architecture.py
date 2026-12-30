#!/usr/bin/env python3
"""Fig. 1 — the instrument: one C++ simulation core, two native apps, one schema (the study text (s3-s4, not released) §3.1).

Output docs/figures/fig1-architecture.pdf (+ 600 dpi PNG) for the docx build. Structure from docs/ARCHITECTURE.md
("Why native + a shared C++ core", "Benchmark runner & logging", "Frame generation — the trained interpolator").
12-02: every box is fitted to its text (tools/diagram_box.py); spare width goes into the gaps, not the boxes.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from diagram_box import Diagram, INK  # noqa: E402

GPU, NPU = "#2a78d6", "#eb6834"          # blue = platform app, orange = NPU runtime
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "figures", "fig1-architecture.pdf")

TRAIN = ("training (PyTorch, nsfg)", "lockstep captures → fusion core → export:\nCore ML package · NNAPI manifest + fp16 weights")
CORE = ("simulation core (C++17, C ABI)", "World::step at a fixed tick\nPCG32 random stream per subsystem\n"
        "state + event hashes per phase\npresets as data (Table S1)\nlockstep jobs: frame k = the same content on every device")
IOS = ("iOS app (Swift + Metal)", "renderer + auxiliary targets\nFG prep / pack / compose passes\nBenchmarkRunner: jobs, phases,\n"
       "one FrameRecord per draw\nGPU timestamps, presentedTime")
AND = ("Android app (Kotlin + Vulkan)", "renderer + auxiliary targets\nFG prep / pack / compose passes\nBenchmarkRunner: jobs, phases,\n"
       "one FrameRecord per draw\nGPU timestamps, Choreographer,\nBatteryManager power")
IOS_NPU, AND_NPU = "Core ML (ANE) · MetalFX FI", "NNAPI (APU · Hexagon)"
SCHEMA = ("per job, on both platforms, one schema (asserted by a host test)",
          "frames.csv: one row per draw · summary.json: percentiles, 34-key device block (null, never estimated), provenance, "
          "interruptions\nMac tools: summarize · aggregate · s53_table (Fig. 5) · verify_runtime (replays the dumps in PyTorch) · "
          "policy_replay (§6.2)")
INNER_FS = 6.0

d = Diagram(6.5, 3.0)
M = 1.5                                                   # outer margin, pt
inner = lambda t: d.size(t, title_fs=INNER_FS)
wi, hi = d.size(*IOS, inner=inner(IOS_NPU))
wa, ha = d.size(*AND, inner=inner(AND_NPU))
wc, hc = d.size(*CORE)
wt, ht = d.size(*TRAIN)
ws, hs = d.size(*SCHEMA)
row_h = max(hi, ha, hc)
DOWN, UP = 13.0, 19.0                                     # gap app row -> schema, app row -> training (label inside)
H = M + hs + DOWN + row_h + UP + ht + M
d.fig.set_size_inches(6.5, H / 72); d.H = H; d.ax.set_ylim(0, H)

# bottom: schema (fitted, centred)
sb = d.box((d.W - ws) / 2, M, *SCHEMA)
# middle row: iOS | core | Android, fitted, spare width split into the two arrow gaps
gap = (d.W - 2 * M - wi - wc - wa) / 2
y_row = sb["y1"] + DOWN
cy = y_row + row_h / 2
bi = d.box(M, cy - hi / 2, *IOS, fc=GPU, tc="white", inner=inner(IOS_NPU))
bc = d.box(bi["x1"] + gap, cy - hc / 2, *CORE, fc=INK, tc="white")
ba = d.box(bc["x1"] + gap, cy - ha / 2, *AND, fc=GPU, tc="white", inner=inner(AND_NPU))
for b, t in ((bi, IOS_NPU), (ba, AND_NPU)):
    w, h = inner(t)
    d.box(b["cx"] - w / 2, b["inner_top"] - h, t, fc=NPU, tc="white", title_fs=INNER_FS)
# top: training (fitted, centred)
bt = d.box((d.W - wt) / 2, H - M - ht, *TRAIN)

d.arrow((bc["x0"], cy), (bi["x1"], cy), style="<|-|>")
d.arrow((bc["x1"], cy), (ba["x0"], cy), style="<|-|>")
top_row = max(bi["y1"], ba["y1"])
d.arrow((bt["x0"] + 12, bt["y0"]), (bi["cx"], bi["y1"]), ls=(0, (2, 2)))
d.arrow((bt["x1"] - 12, bt["y0"]), (ba["cx"], ba["y1"]), ls=(0, (2, 2)))
d.text(d.W / 2, (bt["y0"] + bc["y1"]) / 2, "the exported core, bundled by both apps")
d.arrow((bi["cx"], bi["y0"]), (bi["cx"], sb["y1"]))
d.arrow((ba["cx"], ba["y0"]), (ba["cx"], sb["y1"]))
d.save(OUT)
