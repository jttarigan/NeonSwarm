"""Fig. S2 (review item R2-13(5) / C18): visual-quality crops on particles and on born pixels, from the held-out test
split behind Table 8.

Same data, checkpoint, predictors and region masks as nsfg.regen_table8 and tools/f17_ssim_by_region.py: pilot-v0
test split (seed 12345, stride 1, full 720 x 1280 frames), training/runs/pilot/best.pt (iteration 30 000), predictors
"model" (FusionNet) and "mv_warp_blend" = 0.5 * (warp(f0, -mv0) + warp(f1, mv1)) from nsfg.model.warp_inputs, region
masks = the TARGET frame's ground-truth planes from nsfg.data.Triplets (born = object younger than one 60 Hz frame,
i.e. absent from input t-1; dying = gone before t+1).

Triplet rule (stated, deterministic; born = Triplets' target born plane, counted over the full frame):
  (a) FAST sequence, the triplet with the most born pixels;
  (b) FAST sequence, the median triplet by born-pixel count (rank n // 2 of the ascending sort, ties by triplet order);
  (c) SLOW sequence, the triplet with the most born pixels (SLOW is where the model trails the warp most on born
      pixels in Table 9: 16.0 vs 17.8 dB).
Crop rule: the 96 x 96 window with the most target born pixels (box sum; ties -> first in raster order).
Columns: ground truth, engine-motion warp + blend, model, born/dying mask over a dimmed grey ground truth. Crops are
upscaled with nearest-neighbour (integer factor) so single pixels stay visible. PSNR per crop is computed as Table 8
does (channel-averaged squared error of 0..1 frames, unclamped predictor output) over the whole crop and over the born
pixels inside it.

CPU only, one process (NSFG_DEVICE=cpu). Run from the repo root:
  training/.venv/bin/python tools/figS2_crops.py --out docs/figures/figS2-crops
"""
import argparse, json, os, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "training"))
os.environ.setdefault("NSFG_DEVICE", "cpu")

import numpy as np
import torch
from PIL import Image, ImageDraw, ImageFont
from nsfg.data import Triplets, find_captures
from nsfg.model import FusionNet, warp_inputs
from nsfg.train import to_dev

CROP = 96
DPI = 600
WIDTH_MM = 178.0                      # IEEE double column (--width-mm overrides; main-text Fig. 7: 130 mm, 12-02)
BORN_RGB = (230, 30, 60)              # born pixels in the mask column
DYING_RGB = (30, 120, 255)            # dying pixels
FONT = "/System/Library/Fonts/Helvetica.ttc"


def seq_name(cap):
    return os.path.basename(os.path.dirname(os.path.normpath(cap)))


def born_counts(ds):
    """Target born-pixel count per triplet, exactly as Triplets.__getitem__ builds region[2] (no colour decode)."""
    cap = ds.caps[0]
    out = []
    for _, i in ds.items:
        motion_t, cls_t = cap.aux(i)
        kt = np.rint(cls_t[..., 0])
        dt = float(cap.rows[i]["frame_dt_s"])
        out.append(int(((kt > 0) & (motion_t[..., 2] < dt)).sum()))
    return np.array(out)


def best_window(mask, k=CROP):
    """Top-left (y, x) of the k x k window with the largest mask sum; ties -> first in raster order."""
    s = np.pad(mask.astype(np.int64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    box = s[k:, k:] - s[:-k, k:] - s[k:, :-k] + s[:-k, :-k]
    y, x = np.unravel_index(int(np.argmax(box)), box.shape)
    return int(y), int(x), int(box[y, x])


def psnr(pred, gt, m=None):
    se = ((pred - gt) ** 2).mean(0)
    if m is not None:
        if m.sum() == 0: return float("nan")
        se = se[m > 0.5]
    return float(10 * np.log10(1.0 / max(float(se.mean()), 1e-12)))


def to_u8(x):
    return (np.clip(x.transpose(1, 2, 0), 0, 1) * 255 + 0.5).astype(np.uint8)


@torch.no_grad()
def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", default=os.path.join(ROOT, "datasets/pilot-v0"))
    ap.add_argument("--run", default=os.path.join(ROOT, "training/runs/pilot"))
    ap.add_argument("--out", required=True, help="output stem; writes <stem>.png, <stem>.pdf, <stem>.json")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--width-mm", type=float, default=WIDTH_MM)
    a = ap.parse_args()
    torch.set_num_threads(a.threads)
    t0 = time.time()
    dev = torch.device("cpu")
    ck = torch.load(os.path.join(a.run, "best.pt"), map_location=dev)
    model = FusionNet.from_args(ck["args"]).eval(); model.load_state_dict(ck["model"])
    caps = {seq_name(c): c for c in find_captures(a.data, "test")}
    pick = lambda key: next(c for n, c in caps.items() if f"-{key}-" in n and n.startswith("CAP-S2P2"))

    picks = []
    for label, key, rule in (("a", "FAST", "max"), ("b", "FAST", "median"), ("c", "SLOW", "max")):
        cap = pick(key)
        ds = Triplets([cap], crop=0, stride=1)
        bc = born_counts(ds)
        if rule == "max": n = int(np.argmax(bc))
        else: n = int(np.argsort(bc, kind="stable")[len(bc) // 2])
        picks.append((label, key, rule, cap, ds, n, bc))
        print(f"{key} {rule}: triplet {n} (target frame {ds.items[n][1]}), born px {bc[n]} "
              f"(sequence median {int(np.median(bc))}, max {bc.max()})  {time.time() - t0:.0f} s")

    rows = []
    for label, key, rule, cap, ds, n, bc in picks:
        b = to_dev({k: v.unsqueeze(0) for k, v in ds[n].items()}, dev)
        w0, w1 = warp_inputs(b["f0"], b["f1"], b["p0"], b["p1"])
        preds = {"model": model(b["f0"], b["f1"], b["p0"], b["p1"])[0].numpy(), "warp": (0.5 * (w0 + w1))[0].numpy()}
        gt = b["ft"][0].numpy(); reg = b["region"][0].numpy()
        born, dying = reg[2], reg[3]
        y, x, nb = best_window(born)
        sl = (slice(None), slice(y, y + CROP), slice(x, x + CROP))
        g, bm, dm = gt[sl], born[y:y + CROP, x:x + CROP], dying[y:y + CROP, x:x + CROP]
        row = {"label": label, "sequence": seq_name(cap), "rule": rule, "triplet": n, "target_frame": ds.items[n][1],
               "target_file": ds.caps[0].rows[ds.items[n][1]]["color_file"],
               "born_px_frame": int(bc[n]), "crop_yx": [y, x], "born_px_crop": nb, "dying_px_crop": int(dm.sum()),
               "particle_px_crop": int(reg[0][y:y + CROP, x:x + CROP].sum()),
               "psnr_frame": {p: psnr(v, gt) for p, v in preds.items()},
               "psnr_frame_born": {p: psnr(v, gt, born) for p, v in preds.items()},
               "psnr_crop": {p: psnr(v[sl], g) for p, v in preds.items()},
               "psnr_crop_born": {p: psnr(v[sl], g, bm) for p, v in preds.items()}}
        grey = to_u8(g).astype(np.float32).mean(2, keepdims=True).repeat(3, 2) * 0.45
        ov = grey.copy(); ov[dm > 0.5] = DYING_RGB; ov[bm > 0.5] = BORN_RGB
        row["_img"] = [to_u8(g), to_u8(preds["warp"][sl]), to_u8(preds["model"][sl]), ov.astype(np.uint8)]
        rows.append(row)
        print(f"({label}) {row['sequence']} triplet {n}: crop y{y} x{x}, born {nb} px | crop PSNR warp "
              f"{row['psnr_crop']['warp']:.2f} model {row['psnr_crop']['model']:.2f} | born warp "
              f"{row['psnr_crop_born']['warp']:.2f} model {row['psnr_crop_born']['model']:.2f}  {time.time() - t0:.0f} s")

    # ---- composition (600 dpi, 178 mm wide) ----
    W = int(round(a.width_mm / 25.4 * DPI))
    pt = lambda p: int(round(p / 72 * DPI))
    f_head = ImageFont.truetype(FONT, pt(8), index=1)       # Helvetica Bold
    f_row = ImageFont.truetype(FONT, pt(7.5), index=0)
    f_small = ImageFont.truetype(FONT, pt(7), index=0)
    gap, side = pt(4), pt(5)
    scale = (W - 2 * side - 3 * gap) // (4 * CROP)
    cs = CROP * scale
    side = (W - 4 * cs - 3 * gap) // 2
    compact = a.width_mm < 100            # one IEEE column (12-02): short labels, two-line PSNR captions
    head_h, rowlab_h, sub_h, row_gap = pt(13), pt(11), pt(18 if compact else 10), pt(5)
    H = head_h + len(rows) * (rowlab_h + cs + sub_h + row_gap) + pt(18)        # legend line + note line
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
    cols = (["Truth", "Warp + blend", "Model", "Born / dying"] if compact else
            ["Ground truth", "Warp + blend", "Model", "Born / dying mask"])          # short: fits 130 mm (12-02)
    cx = [side + j * (cs + gap) for j in range(4)]
    for j, c in enumerate(cols):
        d.text((cx[j] + cs // 2, head_h // 2), c, font=f_head, fill="black", anchor="mm")
    yy = head_h
    names = {"a": "FAST, most born pixels", "b": "FAST, median born pixels", "c": "SLOW, most born pixels"}
    nl = "\n" if compact else " "
    for r in rows:
        t = (f"({r['label']}) {names[r['label']]}: triplet {r['triplet']}, {r['born_px_crop']} in crop" if compact else
             f"({r['label']}) {names[r['label']]}: triplet {r['triplet']} (frame {r['target_frame']}), "
             f"{r['born_px_frame']} born px in frame, {r['born_px_crop']} in crop")
        d.text((side, yy + rowlab_h // 2), t, font=f_row, fill="black", anchor="lm")
        yy += rowlab_h
        for j, im in enumerate(r["_img"]):
            tile = Image.fromarray(im).resize((cs, cs), Image.NEAREST)
            img.paste(tile, (cx[j], yy))
            d.rectangle([cx[j] - 1, yy - 1, cx[j] + cs, yy + cs], outline=(150, 150, 150), width=2)
        sub = ["reference",
               f"{r['psnr_crop']['warp']:.1f} dB{nl}(born {r['psnr_crop_born']['warp']:.1f})",
               f"{r['psnr_crop']['model']:.1f} dB{nl}(born {r['psnr_crop_born']['model']:.1f})",
               f"born {r['born_px_crop']}{',' + nl if compact else ', '}dying {r['dying_px_crop']} px"]
        for j, s in enumerate(sub):
            d.multiline_text((cx[j] + cs // 2, yy + cs + sub_h // 2 + pt(1)), s, font=f_small, fill="black",
                             anchor="mm", align="center", spacing=pt(1))
        yy += cs + sub_h + row_gap
    # legend
    lx = side; ly = yy + pt(2)
    for rgb, s in ((BORN_RGB, "born (absent from input t-1)"), (DYING_RGB, "dying (gone before t+1)")):
        d.rectangle([lx, ly - pt(2.5), lx + pt(5), ly + pt(2.5)], fill=rgb)
        d.text((lx + pt(7), ly), s, font=f_small, fill="black", anchor="lm")
        lx += pt(7) + int(d.textlength(s, font=f_small)) + pt(10)
    s = f"{CROP} x {CROP} px crops, nearest-neighbour x{scale}; PSNR over the crop (and over its born pixels)"
    if compact:
        s = f"{CROP} x {CROP} px, nearest-neighbour x{scale}; PSNR: crop (born pixels)"
    d.text((side, ly + pt(10)), s, font=f_small, fill=(80, 80, 80), anchor="lm")

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    img.save(a.out + ".png", dpi=(DPI, DPI))
    img.save(a.out + ".pdf", resolution=DPI)
    meta = {"what": "Fig. S2 crops (R2-13(5)/C18)", "checkpoint": {"path": "training/runs/pilot/best.pt",
            "iter": ck.get("iter"), "args": ck["args"]}, "crop": CROP, "upscale": scale, "dpi": DPI,
            "width_mm": a.width_mm, "torch": torch.__version__, "seconds": time.time() - t0,
            "rows": [{k: v for k, v in r.items() if k != "_img"} for r in rows]}
    json.dump(meta, open(a.out + ".json", "w"), indent=1)
    print(f"-> {a.out}.png/.pdf/.json  {W}x{H} px  iter {ck.get('iter')}  ({time.time() - t0:.0f} s)")


if __name__ == "__main__":
    main()
