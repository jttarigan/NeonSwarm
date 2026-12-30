#!/usr/bin/env python3
"""Candidate paper figures (12-02, the author's request; rebuilt from the student-overview images of 10-02 with the
paper's data): (1) the frame-generation strip: inputs t-1 and t+1, plain 50/50 blend, engine-motion warp + blend,
model, ground truth t; (2) what the engine knows: the rendered frame t-1, its engine masks and its motion vectors.

Same data, checkpoint, predictors and PSNR as tools/figS2_crops.py and Table 8: pilot-v0 test split, training/runs/
pilot/best.pt, "mv_warp_blend" = 0.5 * (warp(f0, -mv0) + warp(f1, mv1)), PSNR = channel-averaged squared error of
0..1 frames, unclamped. Triplet rule (deterministic, not hand-picked): Fig. S2 (b), the S2P2 FAST test sequence's
median triplet by target born pixels. Crop rule: the CROP x CROP window centred on the player (class 4) in the
target frame's class plane, clamped to the frame; it does not look at any predictor. CPU only. Run from the repo root:
  training/.venv/bin/python tools/fig_fg_strip.py --out build/screens/cand      (torch: computes <out>.npz/.json)
  python3 tools/fig_fg_strip.py --draw build/screens/cand                         (matplotlib: draws both figures)
"""
import argparse, colorsys, json, os, sys
import numpy as np
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "training")); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("NSFG_DEVICE", "cpu")
CROP = 300
FIG6 = os.path.join(ROOT, "docs", "figures", "fig6-fgstrip")       # main-text Fig. 6 (12-02)
FIG2B = os.path.join(ROOT, "docs", "figures", "fig2b-planes")      # bottom panel of Fig. 2 (tools/fig2_dataflow.py composes)
COLS = {"solid": (255, 64, 160), "particle": (40, 190, 255), "born": (90, 240, 80), "dying": (255, 150, 20)}


def best_window(m, k=CROP):
    c = np.pad(m, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    s = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    y, x = np.unravel_index(int(np.argmax(s)), s.shape)
    return int(y), int(x)


def hue_motion(mvx, mvy, fg):
    """Motion as colour: hue = direction at full brightness, black off objects."""
    ang = (np.arctan2(mvy, mvx) / (2 * np.pi)) % 1.0
    rgb = np.vectorize(lambda h: colorsys.hsv_to_rgb(h, 0.85, 1.0), otypes=[float, float, float])(ang)
    out = np.stack(rgb, -1); out[~fg] = 0
    return (out * 255).astype(np.uint8)


def panels(fig_w, imgs, titles, out, legend=None, canvas_w=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "sans-serif", "pdf.fonttype": 42, "font.size": 6.5})
    n = len(imgs)
    cw = canvas_w or fig_w
    h = fig_w / n + 0.24 + (0.17 if legend else 0)
    fig, axs = plt.subplots(1, n, figsize=(cw, h))
    for ax, im, t in zip(axs, imgs, titles):
        ax.imshow(im, interpolation="nearest"); ax.set_xticks([]); ax.set_yticks([])
        for s in ax.spines.values(): s.set_linewidth(0.4); s.set_color("#888888")
        ax.set_title(t, fontsize=6.3, pad=2.5, linespacing=1.1)
    if legend:
        fig.legend(handles=legend, loc="lower center", ncol=len(legend), fontsize=6.0, frameon=False,
                   handlelength=1.0, handleheight=0.8, borderaxespad=0.1, columnspacing=1.2)
    m = (cw - fig_w) / 2 / cw
    fig.subplots_adjust(left=m + 0.003 * fig_w / cw, right=1 - m - 0.003 * fig_w / cw, top=1 - 0.22 / h,
                        bottom=(0.17 / h) if legend else 0.01, wspace=0.03)
    fig.savefig(out + ".pdf"); fig.savefig(out + ".png", dpi=600)
    plt.close(fig)
    print("wrote", out + ".pdf/.png")


def draw(stem):
    z = np.load(stem + ".npz"); rec = json.load(open(stem + ".json")); pc = rec["psnr_crop"]
    panels(7.0, [z["f0"], z["f1"], z["blend"], z["warp"], z["model"], z["gt"]],
           ["input: rendered t−1", "input: rendered t+1", f"50/50 blend\n{pc['blend']:.1f} dB",
            f"engine-motion warp + blend\n{pc['warp']:.1f} dB", f"model (NPU weights)\n{pc['model']:.1f} dB",
            "ground truth: rendered t"], FIG6)
    json.dump(rec, open(FIG6 + ".json", "w"), indent=1)
    planes_2x2(z)


def planes_2x2(z):
    """Fig. 3's bottom panels: 2 x 2, one column wide, the legend (mask colours + motion direction) as the fourth
    panel (12-02, the author)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    plt.rcParams.update({"font.family": "sans-serif", "pdf.fonttype": 42})
    CW, P, GX, TT, GY = 3.4, 1.35, 0.12, 0.17, 0.05            # inches: canvas, panel, gap, title strip, row gap
    H = 2 * (P + TT) + GY
    x0 = (CW - 2 * P - GX) / 2
    fig = plt.figure(figsize=(CW, H))
    pos = [(x0, H - TT - P), (x0 + P + GX, H - TT - P), (x0, 0), (x0 + P + GX, 0)]
    axs = [fig.add_axes([x / CW, y / H, P / CW, P / H]) for x, y in pos]
    for ax, im, t in zip(axs, (z["f0"], z["masks"], z["motion"]),
                         ("rendered frame t−1", "engine masks", "engine motion vectors")):
        ax.imshow(im, interpolation="nearest"); ax.set_title(t, fontsize=6.3, pad=2.5)
        ax.set_xticks([]); ax.set_yticks([])
        for s in ax.spines.values(): s.set_linewidth(0.4); s.set_color("#888888")
    ax = axs[3]; ax.set_xlim(0, P * 72); ax.set_ylim(0, P * 72); ax.axis("off")
    ax.set_title("legend", fontsize=6.3, pad=2.5)
    y = P * 72 - 8
    for k, l in (("solid", "solid (enemies, player)"), ("particle", "particle"), ("born", "born this frame"),
                 ("dying", "dying next frame")):
        ax.add_patch(Rectangle((2, y - 3.5), 9, 7, color=np.array(COLS[k]) / 255, lw=0))
        ax.text(15, y, l, fontsize=6.0, va="center"); y -= 11.5
    n = 400                                                    # direction wheel in image coordinates (y down)
    g = np.arange(n) - (n - 1) / 2
    vx, vy = np.meshgrid(g, g); r = np.hypot(vx, vy) / (n / 2)
    w = hue_motion(vx, vy, np.ones_like(vx, bool)); rgba = np.dstack([w, np.where(r <= 1, 255, 0).astype(np.uint8)])
    ax.imshow(rgba, extent=(2, 40, 4, 42), interpolation="nearest", zorder=2)
    ax.set_xlim(0, P * 72); ax.set_ylim(0, P * 72); ax.set_aspect("auto")
    ax.text(46, 23, "motion direction\n(black: no object)", fontsize=6.0, va="center", linespacing=1.15)
    fig.savefig(FIG2B + ".pdf"); fig.savefig(FIG2B + ".png", dpi=600); plt.close(fig)
    print("wrote", FIG2B + ".pdf/.png")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(ROOT, "datasets/pilot-v0"))
    ap.add_argument("--run", default=os.path.join(ROOT, "training/runs/pilot"))
    ap.add_argument("--out")
    ap.add_argument("--draw")
    a = ap.parse_args()
    if a.draw:
        return draw(a.draw)
    import torch
    from nsfg.data import Triplets
    from nsfg.model import FusionNet, warp_inputs
    from figS2_crops import find_captures, seq_name, born_counts, psnr, to_u8
    torch.set_num_threads(4)
    ck = torch.load(os.path.join(a.run, "best.pt"), map_location="cpu")
    model = FusionNet.from_args(ck["args"]).eval(); model.load_state_dict(ck["model"])
    cap = next(c for n, c in {seq_name(c): c for c in find_captures(a.data, "test")}.items()
               if n.startswith("CAP-S2P2") and "-FAST-" in n)
    ds = Triplets([cap], crop=0, stride=1)
    bc = born_counts(ds)
    n = int(np.argsort(bc, kind="stable")[len(bc) // 2])
    from nsfg.train import to_dev
    b = to_dev({k: v.unsqueeze(0) for k, v in ds[n].items()}, "cpu")   # frames uint8 -> 0..1 float, as Fig. S2
    with torch.no_grad():
        w0, w1 = warp_inputs(b["f0"], b["f1"], b["p0"], b["p1"])
        pred = {"blend": (0.5 * (b["f0"] + b["f1"]))[0].numpy(), "warp": (0.5 * (w0 + w1))[0].numpy(),
                "model": model(b["f0"], b["f1"], b["p0"], b["p1"])[0].numpy()}
    gt, f0, f1 = b["ft"][0].numpy(), b["f0"][0].numpy(), b["f1"][0].numpy()
    reg = b["region"][0].numpy()
    _, cls_t = ds.caps[0].aux(ds.items[n][1])
    py, px = np.argwhere(np.rint(cls_t[..., 0]) == 4).mean(0)
    H_, W_ = gt.shape[1:]
    y = int(np.clip(round(py) - CROP // 2, 0, H_ - CROP)); x = int(np.clip(round(px) - CROP // 2, 0, W_ - CROP))
    sl = (slice(None), slice(y, y + CROP), slice(x, x + CROP))
    rec = {"sequence": seq_name(cap), "triplet": n, "target_frame": ds.items[n][1], "crop_yx": [y, x], "crop": CROP,
           "psnr_frame": {k: psnr(v, gt) for k, v in pred.items()},
           "psnr_crop": {k: psnr(v[sl], gt[sl]) for k, v in pred.items()}}
    c = lambda t: to_u8(t[sl])
    pl = b["p0"][0].numpy()[:, y:y + CROP, x:x + CROP]   # planes of frame t-1: mvx, mvy, born, dying, particle, solid
    masks = np.zeros((CROP, CROP, 3), np.uint8)
    for name, idx in (("particle", 4), ("solid", 5), ("dying", 3), ("born", 2)):
        masks[pl[idx] > 0.5] = COLS[name]
    fg = (pl[4] > 0.5) | (pl[5] > 0.5)
    np.savez_compressed(a.out + ".npz", f0=c(f0), f1=c(f1), blend=c(pred["blend"]), warp=c(pred["warp"]),
                        model=c(pred["model"]), gt=c(gt), masks=masks, motion=hue_motion(pl[0], pl[1], fg))
    json.dump(rec, open(a.out + ".json", "w"), indent=1)
    print(json.dumps(rec))


if __name__ == "__main__":
    main()
