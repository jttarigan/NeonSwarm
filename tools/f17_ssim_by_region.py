"""F17 (RE-20261201-1, FABLE_PLAN_20261201.md row F17): SSIM by region beside Table 8's PSNR, and Table 9 (born-pixel
PSNR and born-plane coverage by motion preset) at stride 1 instead of nsfg.diagnose's stride 5.

Same data, checkpoint, predictors, triplets and region masks as nsfg.regen_table8 (Table 8): pilot-v0 test split
(seed 12345, 5 sequences x 298 triplets, stride 1, full 720x1280 frames), runs/pilot/best.pt, predictors model /
mv_warp_blend / blend / repeat, region masks = the TARGET frame's ground-truth planes (nsfg.data: particle, solid,
born, dying). Table 9 columns as nsfg.diagnose (born PSNR of six predictors; coverage of the target born pixels by
f1's input born plane, warped to t, window 1 and 2; unwarped 9-px-dilated "raw" coverage).

SSIM definition (Wang et al. 2004 constants): 8-bit frames scaled to 0..1 (data range L = 1), Gaussian window 11x11,
sigma 1.5, C1 = (0.01 L)^2, C2 = (0.03 L)^2, local statistics by separable Gaussian filtering with reflect padding so
the SSIM map covers every pixel (and the region pixel counts equal Table 8's). Primary: per-channel SSIM maps of the
sRGB-encoded R, G, B averaged over the three channels (the analogue of Table 8's channel-averaged squared error);
secondary: SSIM of luma Y = 0.299 R + 0.587 G + 0.114 B. Region SSIM = mean of the per-pixel SSIM map over that
region's pixels pooled over all test frames (pixel-weighted, as Table 8 pools squared error).

CPU only (one process, NSFG_DEVICE=cpu: MPS lacks border grid_sample). Run from the repo root:
  training/.venv/bin/python tools/f17_ssim_by_region.py --out docs/re/RE-20261201-1/data/f17_ssim.json
"""
import argparse, json, os, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "training"))
os.environ.setdefault("NSFG_DEVICE", "cpu")

import numpy as np
import torch
import torch.nn.functional as F
from nsfg.data import Triplets, find_captures, planes, REGION_NAMES
from nsfg.model import FusionNet, warp_inputs, warp
from nsfg.metrics import psnr_sums, to_psnr
from nsfg.train import to_dev

PREDS = ["model", "mv_warp_blend", "blend", "repeat"]
DIAG_PREDS = ["repeat", "blend", "mv_warp_blend", "warped_f1", "raw_f1", "model"]
REGIONS = ["whole"] + REGION_NAMES
WIN, SIGMA, C1, C2 = 11, 1.5, 0.01 ** 2, 0.03 ** 2


def gauss1d():
    x = torch.arange(WIN, dtype=torch.float64) - WIN // 2
    g = torch.exp(-x ** 2 / (2 * SIGMA ** 2))
    return (g / g.sum()).float()


G = gauss1d()


def filt(x):
    """Separable Gaussian, reflect padding, depthwise; x [B,C,H,W]."""
    c = x.shape[1]
    p = WIN // 2
    x = F.pad(x, (p, p, p, p), mode="reflect")
    x = F.conv2d(x, G.view(1, 1, 1, WIN).expand(c, 1, 1, WIN).contiguous(), groups=c)
    return F.conv2d(x, G.view(1, 1, WIN, 1).expand(c, 1, WIN, 1).contiguous(), groups=c)


def ssim_map(x, y):
    """Per-pixel, per-channel SSIM map [B,C,H,W]."""
    mx, my = filt(x), filt(y)
    sxx = filt(x * x) - mx * mx
    syy = filt(y * y) - my * my
    sxy = filt(x * y) - mx * my
    return ((2 * mx * my + C1) * (2 * sxy + C2)) / ((mx * mx + my * my + C1) * (sxx + syy + C2))


def luma(x):
    return 0.299 * x[:, 0:1] + 0.587 * x[:, 1:2] + 0.114 * x[:, 2:3]


def region_sums(m, region):
    """m [1,1,H,W] map, region [1,R,H,W] -> sums over whole + each region (float64)."""
    return torch.tensor([m.sum().item()] + (m * region).sum((0, 2, 3)).tolist(), dtype=torch.float64)


def self_test():
    """Brute-force check of the filtered statistics on a small random pair (direct weighted sums, reflect padding)."""
    rng = np.random.default_rng(0)
    a, b = rng.random((1, 1, 24, 20)), rng.random((1, 1, 24, 20))
    fast = ssim_map(torch.tensor(a, dtype=torch.float32), torch.tensor(b, dtype=torch.float32))[0, 0].numpy()
    g = G.double().numpy(); w = np.outer(g, g); p = WIN // 2
    ap, bp = np.pad(a[0, 0], p, mode="reflect"), np.pad(b[0, 0], p, mode="reflect")
    slow = np.zeros_like(fast, dtype=np.float64)
    for i in range(24):
        for j in range(20):
            pa, pb = ap[i:i + WIN, j:j + WIN], bp[i:i + WIN, j:j + WIN]
            mx, my = (w * pa).sum(), (w * pb).sum()
            sxx, syy, sxy = (w * pa * pa).sum() - mx * mx, (w * pb * pb).sum() - my * my, (w * pa * pb).sum() - mx * my
            slow[i, j] = ((2 * mx * my + C1) * (2 * sxy + C2)) / ((mx * mx + my * my + C1) * (sxx + syy + C2))
    ident = ssim_map(torch.tensor(a, dtype=torch.float32), torch.tensor(a, dtype=torch.float32))
    return float(np.abs(fast - slow).max()), float((ident - 1).abs().max())


def preset_of(cap):
    return "-".join(os.path.basename(os.path.dirname(os.path.normpath(cap))).split("-")[1:3])


@torch.no_grad()
def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", default=os.path.join(ROOT, "datasets/pilot-v0"))
    ap.add_argument("--run", default=os.path.join(ROOT, "training/runs/pilot"))
    ap.add_argument("--out", required=True); ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--stride", type=int, default=1); ap.add_argument("--limit", type=int, default=0, help="smoke: triplets per sequence")
    a = ap.parse_args()
    torch.set_num_threads(a.threads)
    err_bf, err_id = self_test()
    print(f"self-test: max |fast - brute force| = {err_bf:.2e}, max |SSIM(x,x) - 1| = {err_id:.2e}")
    dev = torch.device("cpu")
    ck = torch.load(os.path.join(a.run, "best.pt"), map_location=dev)
    model = FusionNet.from_args(ck["args"]).eval(); model.load_state_dict(ck["model"])
    caps = find_captures(a.data, "test")
    z = lambda n: torch.zeros(n, dtype=torch.float64)
    nR = len(REGIONS)
    seqs = {}
    T = {"px": z(nR), "ssim": {p: z(nR) for p in PREDS}, "ssimY": {p: z(nR) for p in PREDS},
         "se": {p: z(nR) for p in PREDS}}
    t0 = time.time()
    for cap in caps:
        name = os.path.basename(os.path.dirname(os.path.normpath(cap)))
        ds = Triplets([cap], crop=0, stride=a.stride)
        S = {"px": z(nR), "ssim": {p: z(nR) for p in PREDS}, "ssimY": {p: z(nR) for p in PREDS},
             "se": {p: z(nR) for p in PREDS},
             "diag": {"frames": 0, "born_px": 0.0, "whole_px": 0.0, "gt_sum": 0.0, "cover1": 0.0, "cover2": 0.0,
                      "cover1_raw": 0.0, "cover2_raw": 0.0, "born_se": {p: 0.0 for p in DIAG_PREDS}}}
        n_items = len(ds) if not a.limit else min(a.limit, len(ds))
        for n in range(n_items):
            b = to_dev({k: v.unsqueeze(0) for k, v in ds[n].items()}, dev)
            w0, w1 = warp_inputs(b["f0"], b["f1"], b["p0"], b["p1"])
            out = {"model": model(b["f0"], b["f1"], b["p0"], b["p1"]), "mv_warp_blend": 0.5 * (w0 + w1),
                   "blend": 0.5 * (b["f0"] + b["f1"]), "repeat": b["f0"], "warped_f1": w1, "raw_f1": b["f1"]}
            reg, ft = b["region"], b["ft"]
            S["px"] += torch.tensor([float(reg[0, 0].numel())] + reg.sum((0, 2, 3)).tolist(), dtype=torch.float64)
            yt = luma(ft)
            for p in PREDS:
                m = ssim_map(out[p], ft).mean(1, keepdim=True)
                S["ssim"][p] += region_sums(m, reg)
                S["ssimY"][p] += region_sums(ssim_map(luma(out[p]), yt), reg)
                s, _ = psnr_sums(out[p], ft, reg); S["se"][p] += s
            # Table 9 (as nsfg.diagnose, here at stride a.stride)
            D = S["diag"]; born = reg[:, 2:3]; D["frames"] += 1
            D["born_px"] += born.sum().item(); D["whole_px"] += born.numel()
            D["gt_sum"] += (ft.mean(1, keepdim=True) * born).sum().item()
            for p in DIAG_PREDS:
                D["born_se"][p] += (((out[p] - ft) ** 2).mean(1, keepdim=True) * born).sum().item()
            _, i = ds.items[n]
            p1w2 = torch.from_numpy(planes(ds.caps[0], i + 1, 2.0)).unsqueeze(0)
            for key, p1 in (("cover1", b["p1"]), ("cover2", p1w2)):
                flag = warp(p1[:, 2:3], p1[:, 0:2])
                D[key] += ((flag > 0.5).float() * born).sum().item()
                D[key + "_raw"] += ((F.max_pool2d(p1[:, 2:3], 9, 1, 4) > 0.5).float() * born).sum().item()
            if n % 25 == 0:
                print(f"\r{name}: {n + 1}/{n_items}  {time.time() - t0:.0f} s", end="", flush=True)
        for k in ("px",): T[k] += S[k]
        for k in ("ssim", "ssimY", "se"):
            for p in PREDS: T[k][p] += S[k][p]
        seqs[name] = {"preset": preset_of(cap), "triplets": n_items, "px": S["px"].tolist(),
                      "ssim_sum": {p: S["ssim"][p].tolist() for p in PREDS},
                      "ssimY_sum": {p: S["ssimY"][p].tolist() for p in PREDS},
                      "se_sum": {p: S["se"][p].tolist() for p in PREDS}, "diag": S["diag"]}
    print()
    px = T["px"].clamp(min=1)
    res = {"what": "F17 SSIM by region (Table 8 regions) + Table 9 at stride %d" % a.stride,
           "ssim_def": {"window": WIN, "sigma": SIGMA, "C1": C1, "C2": C2, "data_range": 1.0, "padding": "reflect",
                        "primary": "mean of per-channel sRGB R,G,B SSIM maps", "secondary": "luma Y (BT.601 weights)",
                        "pooling": "pixel-weighted mean of the SSIM map over region pixels, all test frames"},
           "self_test": {"max_abs_vs_bruteforce": err_bf, "max_abs_identity": err_id},
           "checkpoint": {"iter": ck.get("iter"), "args": ck["args"]}, "stride": a.stride, "limit": a.limit,
           "torch": torch.__version__, "threads": a.threads, "seconds": time.time() - t0, "regions": REGIONS,
           "px": T["px"].tolist(),
           "ssim": {p: dict(zip(REGIONS, (T["ssim"][p] / px).tolist())) for p in PREDS},
           "ssimY": {p: dict(zip(REGIONS, (T["ssimY"][p] / px).tolist())) for p in PREDS},
           "psnr": {p: dict(zip(REGIONS, to_psnr(T["se"][p], T["px"]))) for p in PREDS},
           "sequences": seqs}
    # Table 9 rows per preset + ALL
    def psnr(se, n): return float(10 * np.log10(1.0 / max(se / max(n, 1), 1e-12)))
    rows, tot = [], None
    for name, s in list(seqs.items()) + [("ALL", None)]:
        if s is None: d = tot; preset = "ALL"
        else:
            d = s["diag"]; preset = s["preset"]
            if tot is None: tot = json.loads(json.dumps(d))
            else:
                for f in ("frames", "born_px", "whole_px", "gt_sum", "cover1", "cover2", "cover1_raw", "cover2_raw"): tot[f] += d[f]
                for p in DIAG_PREDS: tot["born_se"][p] += d["born_se"][p]
        bp = max(d["born_px"], 1)
        rows.append({"preset": preset, "frames": d["frames"], "born_px_per_frame": d["born_px"] / max(d["frames"], 1),
                     "born_share_pct": 100 * d["born_px"] / max(d["whole_px"], 1), "gt_mean_in_born": d["gt_sum"] / bp,
                     "cover_w1_pct": 100 * d["cover1"] / bp, "cover_w2_pct": 100 * d["cover2"] / bp,
                     "cover_w1_raw_pct": 100 * d["cover1_raw"] / bp, "cover_w2_raw_pct": 100 * d["cover2_raw"] / bp,
                     "born_psnr": {p: psnr(d["born_se"][p], d["born_px"]) for p in DIAG_PREDS}})
    res["table9"] = rows
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(res, open(a.out, "w"), indent=1)
    print("region        " + "".join(f"{p:>16}" for p in PREDS) + "   (SSIM RGB | SSIM Y | PSNR dB)")
    for r in REGIONS:
        print(f"{r:<12} " + "".join(f"  {res['ssim'][p][r]:.4f}|{res['ssimY'][p][r]:.4f}|{res['psnr'][p][r]:5.2f}" for p in PREDS))
    for r in rows:
        print(f"{r['preset']:<14}{r['frames']:>5} cov w1 {r['cover_w1_pct']:5.1f} w2 {r['cover_w2_pct']:5.1f} | born PSNR "
              + " ".join(f"{p} {r['born_psnr'][p]:.2f}" for p in DIAG_PREDS))
    print(f"-> {a.out}  ({time.time() - t0:.0f} s)")


if __name__ == "__main__":
    main()
