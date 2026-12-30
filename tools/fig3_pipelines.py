#!/usr/bin/env python3
"""Fig. 3 — the SERIAL / ASYNC / ASYNC2 frame-generation pipelines as slot diagrams (the study text (s3-s4, not released) §3.4).

Schematic durations (fractions of one present period), not measurements; the schedule is the one described in
docs/ARCHITECTURE.md "Pipelines" and "ASYNC2". Output: docs/figures/fig3-pipelines.pdf (vector) for the docx build.
"""
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch, Rectangle

GPU, NPU, INK, WAIT = "#2a78d6", "#eb6834", "#333333", "#bdbdbd"   # dataviz palette slots 1 and 2 (validated)
SC, PR, PK, CP, PS = 0.30, 0.04, 0.16, 0.08, 0.04                      # scene, prep, pack, compose, present submit
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "figures", "fig3-pipelines.pdf")

plt.rcParams.update({"font.size": 7.5, "font.family": "sans-serif", "pdf.fonttype": 42})


def fr(i):
    """Frame index relative to k: fr(0) = "k", fr(-1) = "k−1", fr(1) = "k+1"."""
    return "k" if i == 0 else ("k%+d" % i).replace("-", "−")


def gpu_chain(r, start, parts):
    """Consecutive GPU boxes from `start`; returns (boxes, end)."""
    t, boxes = r + start, []
    for name, w in parts:
        boxes.append(("GPU", t, w, name))
        t += w
    return boxes, t


def serial(r, o=0):
    boxes, t = gpu_chain(r, 0, [("scene " + fr(o), SC), ("prep", PR), ("pack", PK)])
    npu = 0.28
    boxes += [("NPU", t, npu, f"infer ({fr(o-1)},{fr(o)})"), ("WAIT", t, npu, "wait"), ("GPU", t + npu, CP, "compose"),
              ("GPU", r + 1, PS, "")]
    shown = {r + 1: f"gen({fr(o-1)},{fr(o)})", r + 2: "real " + fr(o)}
    budget = (t, t + npu, "NPU budget: inside the render slot")
    return boxes, shown, budget


def async1(r, o=0):
    boxes, t = gpu_chain(r, 0, [("", PS), ("scene " + fr(o), SC), ("prep", PR), ("pack", PK)])
    end = r + 1.22
    boxes += [("NPU", t, end - t, f"infer ({fr(o-1)},{fr(o)})"), ("GPU", end, CP, "compose")]
    shown = {r + 1: "real " + fr(o-1), r + 2: f"gen({fr(o-1)},{fr(o)})"}
    budget = (t, end, "NPU budget: to the in-between slot's compose (≈ +1 period)")
    return boxes, shown, budget


def async2(r, o=0):
    boxes, t = gpu_chain(r, 0, [("", PS), ("scene " + fr(o), SC), ("prep", PR), ("pack", PK)])
    end = r + 1.82
    boxes += [("NPU", t, end - t, f"infer ({fr(o-1)},{fr(o)})"), ("GPU", r + 1, PS, ""), ("GPU", end, CP, "compose")]
    shown = {r + 1: f"gen({fr(o-2)},{fr(o-1)})", r + 2: "real " + fr(o-1)}
    budget = (t, end, "NPU + compose budget: two periods minus the render slot's GPU time")
    return boxes, shown, budget


PIPES = [("SERIAL  (latency +1 period)", serial), ("ASYNC  (+2 periods)", async1), ("ASYNC2  (+3 periods)", async2)]
LANE = {"GPU": 1.5, "NPU": 0.0}
SHOWN = -0.72
H = 0.62

fig, axes = plt.subplots(3, 1, figsize=(6.5, 4.2), sharex=True)
for ax, (title, fn) in zip(axes, PIPES):
    for r, o, alpha in ((0, 0, 1.0), (2, 1, 0.3)):             # pair (k−1,k) in full, the next pair faded
        boxes, shown, budget = fn(r, o)
        for lane, t, w, name in boxes:
            if lane == "WAIT":
                ax.add_patch(Rectangle((t, LANE["GPU"] - H / 2), w, H, facecolor="none", edgecolor=WAIT,
                                       hatch="////", lw=0.6, alpha=alpha))
                if alpha == 1.0:
                    ax.text(t + w / 2, LANE["GPU"], name, ha="center", va="center", fontsize=6.5, color="#555555")
                continue
            color = GPU if lane == "GPU" else NPU
            if name == "":                                       # a present submit: a dark tick at the slot start
                ax.add_patch(Rectangle((t, LANE["GPU"] - H / 2), w, H, facecolor=INK, edgecolor="white", lw=0.5, alpha=alpha))
                continue
            ax.add_patch(Rectangle((t, LANE[lane] - H / 2), w, H, facecolor=color, edgecolor="white", lw=0.5, alpha=alpha))
            if alpha == 1.0 and w >= 0.12:
                ax.text(t + w / 2, LANE[lane], name if w >= 0.45 or lane == "GPU" else "infer", ha="center",
                        va="center", fontsize=6.5, color="white")
        for x, label in shown.items():
            if x >= 4:
                continue
            ax.annotate(label, (x, SHOWN), ha="left", va="center", fontsize=6.5, color=INK, alpha=max(alpha, 0.45),
                        xytext=(3, 0), textcoords="offset points")
        if alpha == 1.0:
            t0, t1, label = budget
            ax.annotate("", (t0, 0.62), (t1, 0.62), arrowprops=dict(arrowstyle="<->", lw=0.7, color=INK, shrinkA=0, shrinkB=0))
            ax.text((t0 + t1) / 2, 0.74, label, ha="center", va="bottom", fontsize=6.3, color=INK)
    for x in range(0, 5):
        ax.axvline(x, color="#888888", lw=0.6, ls=(0, (2, 2)), zorder=0)
    ax.set_xlim(-0.02, 4.02)
    ax.set_ylim(-1.0, 2.05)
    ax.set_yticks([LANE["GPU"], LANE["NPU"], SHOWN])
    ax.set_yticklabels(["GPU", "NPU", "on screen"], fontsize=7)
    ax.tick_params(axis="y", length=0)
    ax.set_title(title, loc="left", fontsize=7.5, pad=2)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color("#888888")

ax = axes[-1]
ax.set_xticks(range(0, 5))
ax.set_xticklabels(["vsync 0", "1", "2", "3", "4"], fontsize=7)
ax.set_xlabel("time, in present periods   (render slot k = [0, 1), in-between slot = [1, 2), render slot k+1 = [2, 3), …)",
              fontsize=7)
handles = [Patch(facecolor=GPU, label="GPU pass"), Patch(facecolor=NPU, label="NPU inference"),
           Patch(facecolor="none", edgecolor=WAIT, hatch="////", label="render thread waits"),
           Patch(facecolor=INK, label="present submitted at the slot start")]
fig.legend(handles=handles, loc="upper right", ncol=4, fontsize=6.5, frameon=False, bbox_to_anchor=(0.99, 1.0))
fig.subplots_adjust(left=0.09, right=0.99, top=0.91, bottom=0.10, hspace=0.70)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
fig.savefig(OUT)
fig.savefig(OUT.replace(".pdf", ".png"), dpi=600)
print("wrote", OUT)
