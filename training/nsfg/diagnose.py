"""Born-pixel diagnosis on the test split: why did the pilot gain nothing on born pixels?
python -m nsfg.diagnose --data data/pilot-v0 --run runs/pilot [--stride 5]

Per motion preset and overall it reports, on the target frame's BORN region (objects < 1 frame old at t):
  * pixel counts and mean brightness of the ground truth there (is there anything to predict?)
  * PSNR of: repeat, blend, mv-warp blend, warped f1 alone, raw f1 alone, the trained model
      - warped f1 alone = what a perfect blend mask would select (born objects exist only in f1)
      - raw f1 alone    = is the engine-mv warp helping or hurting on these pixels?
  * coverage: fraction of target born pixels that the INPUT planes flag as born (after warping) with a
    1-frame window (pilot) vs a 2-frame window (--born-window 2) — the hypothesis behind run `born2`.
Light on CPU (one worker) so it can run beside other work."""
import argparse, json, os
import numpy as np
import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader
from .data import Triplets, Capture, find_captures, planes, REGION_NAMES
from .model import FusionNet, warp_inputs, warp
from .train import pick_device, to_dev


def preset_of(path):
    base = os.path.basename(os.path.dirname(path))       # CAP-S2P2-FAST-s12345-w25
    return "-".join(base.split("-")[1:3])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", default="data/pilot-v0"); ap.add_argument("--run", default="runs/pilot")
    ap.add_argument("--stride", type=int, default=5); ap.add_argument("--out", default=None)
    a = ap.parse_args()
    dev = pick_device()
    torch.set_num_threads(int(os.environ.get("NSFG_THREADS", "1")))
    ck = torch.load(os.path.join(a.run, "best.pt"), map_location=dev)
    ra = ck["args"]
    model = FusionNet.from_args(ra).to(dev).eval()
    model.load_state_dict(ck["model"])
    caps = find_captures(a.data, "test")
    preds = ["repeat", "blend", "mv_warp_blend", "warped_f1", "raw_f1", "model"]
    stats = {}   # preset -> accumulators

    def acc(preset):
        if preset not in stats:
            stats[preset] = {"frames": 0, "born_px": 0.0, "gt_mean": 0.0, "gt_max_sum": 0.0,
                             "se": {p: 0.0 for p in preds}, "cover1": 0.0, "cover2": 0.0, "cover1_raw": 0.0, "cover2_raw": 0.0,
                             "whole_se": {p: 0.0 for p in preds}, "whole_px": 0.0}
        return stats[preset]

    with torch.no_grad():
        for cap_dir in caps:
            preset = preset_of(cap_dir)
            ds1 = Triplets([cap_dir], crop=0, stride=a.stride, born_window=1.0)
            ds2 = Triplets([cap_dir], crop=0, stride=a.stride, born_window=2.0)
            for n in range(len(ds1)):
                b = to_dev({k: v.unsqueeze(0) for k, v in ds1[n].items()}, dev)
                p1w2 = ds2[n]["p1"].unsqueeze(0).to(dev)
                w0, w1 = warp_inputs(b["f0"], b["f1"], b["p0"], b["p1"])
                out = {"repeat": b["f0"], "blend": 0.5 * (b["f0"] + b["f1"]), "mv_warp_blend": 0.5 * (w0 + w1),
                       "warped_f1": w1, "raw_f1": b["f1"], "model": model(b["f0"], b["f1"], b["p0"], b["p1"])}
                born = b["region"][:, 2:3]                                   # target born mask [1,1,H,W]
                s = acc(preset); s["frames"] += 1
                npx = born.sum().item(); s["born_px"] += npx
                s["gt_mean"] += (b["ft"].mean(1, keepdim=True) * born).sum().item()
                s["whole_px"] += born.numel()
                for p in preds:
                    se = ((out[p] - b["ft"]) ** 2).mean(1, keepdim=True)
                    s["se"][p] += (se * born).sum().item(); s["whole_se"][p] += se.sum().item()
                # coverage of the target born pixels by the input born plane of f1 (warped to t, as the model sees it)
                for key, p1 in (("cover1", b["p1"]), ("cover2", p1w2)):
                    flag = warp(p1[:, 2:3], p1[:, 0:2])
                    s[key] += ((flag > 0.5).float() * born).sum().item()
                    s[key + "_raw"] += ((F.max_pool2d(p1[:, 2:3], 9, 1, 4) > 0.5).float() * born).sum().item()   # unwarped, 9px dilated
                if n % 20 == 0: print(f"\r{preset}: {n + 1}/{len(ds1)}   ", end="", flush=True)
    print()

    def psnr(se, n): return 10 * np.log10(1.0 / max(se / max(n, 1), 1e-12))
    rows = []
    tot = {"frames": 0, "born_px": 0.0, "gt_mean": 0.0, "se": {p: 0.0 for p in preds}, "cover1": 0.0, "cover2": 0.0, "cover1_raw": 0.0, "cover2_raw": 0.0,
           "whole_se": {p: 0.0 for p in preds}, "whole_px": 0.0}
    for k, s in list(stats.items()) + [("ALL", None)]:
        if s is None: s = tot
        else:
            for f in ("frames", "born_px", "gt_mean", "cover1", "cover2", "cover1_raw", "cover2_raw", "whole_px"): tot[f] += s[f]
            for p in preds: tot["se"][p] += s["se"][p]; tot["whole_se"][p] += s["whole_se"][p]
        r = {"preset": k, "frames": s["frames"], "born_px_per_frame": s["born_px"] / max(s["frames"], 1),
             "born_share_pct": 100 * s["born_px"] / max(s["whole_px"], 1), "gt_mean_in_born": s["gt_mean"] / max(s["born_px"], 1),
             "cover_w1_pct": 100 * s["cover1"] / max(s["born_px"], 1), "cover_w2_pct": 100 * s["cover2"] / max(s["born_px"], 1),
             "cover_w1_raw_pct": 100 * s["cover1_raw"] / max(s["born_px"], 1), "cover_w2_raw_pct": 100 * s["cover2_raw"] / max(s["born_px"], 1),
             "born_psnr": {p: psnr(s["se"][p], s["born_px"]) for p in preds},
             "whole_psnr": {p: psnr(s["whole_se"][p], s["whole_px"]) for p in preds}}
        rows.append(r)
    hdr = f"{'preset':<12}{'frames':>7}{'born px':>9}{'share%':>8}{'gt mean':>9}{'cov w1%':>9}{'cov w2%':>9}{'raw w1%':>9}{'raw w2%':>9} | born PSNR: " + "".join(f"{p:>14}" for p in preds)
    print(hdr)
    for r in rows:
        print(f"{r['preset']:<12}{r['frames']:>7}{r['born_px_per_frame']:>9.0f}{r['born_share_pct']:>8.3f}{r['gt_mean_in_born']:>9.3f}"
              f"{r['cover_w1_pct']:>9.1f}{r['cover_w2_pct']:>9.1f}{r['cover_w1_raw_pct']:>9.1f}{r['cover_w2_raw_pct']:>9.1f} | " + "".join(f"{r['born_psnr'][p]:>14.2f}" for p in preds))
    print("whole-frame PSNR (ALL): " + "  ".join(f"{p} {rows[-1]['whole_psnr'][p]:.2f}" for p in preds))
    out = a.out or os.path.join(a.run, "diagnose_born.json")
    json.dump({"args": vars(a), "run_args": ra, "rows": rows}, open(out, "w"), indent=2)
    print(f"→ {out}")


if __name__ == "__main__":
    main()
