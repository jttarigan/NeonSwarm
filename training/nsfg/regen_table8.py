"""Regenerate Table 8 (PSNR by region, test split) from the stored pilot checkpoint and the test captures, and archive
the raw sums behind it (AS13, DA-20261126-1, 2026-11-28): per test sequence and region, the squared-error sum and
the pixel count of every predictor, plus the checkpoint and split ids, so the table can be recomputed without a GPU.
python -m nsfg.regen_table8 --data ../datasets/pilot-v0 --run runs/pilot --out ../docs/quality/table8_pilot_sums.json
Definitions as nsfg.train.evaluate (the code that wrote metrics.json): stride 1 over every test triplet, full frames,
squared error averaged over the three channels of the 8-bit frames scaled to 0..1, pooled per region (one MSE per
region over all frames, not a mean of per-frame PSNRs). Region masks = the target frame's ground-truth planes
(nsfg.data.REGION_NAMES). Table 9's born rows and coverage come from nsfg.diagnose (stride 5), rerun separately."""
import argparse, hashlib, json, os, time
import torch
from .data import Triplets, find_captures, REGION_NAMES
from .model import FusionNet, warp_inputs
from .metrics import psnr_sums, to_psnr
from .train import pick_device, to_dev

PREDS = ["model", "mv_warp_blend", "blend", "repeat"]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""): h.update(chunk)
    return h.hexdigest()


@torch.no_grad()
def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", default="../datasets/pilot-v0"); ap.add_argument("--run", default="runs/pilot")
    ap.add_argument("--out", required=True); ap.add_argument("--threads", type=int, default=4)
    a = ap.parse_args()
    dev = pick_device(); torch.set_num_threads(a.threads)
    ckp = os.path.join(a.run, "best.pt")
    ck = torch.load(ckp, map_location=dev)
    model = FusionNet.from_args(ck["args"]).to(dev).eval(); model.load_state_dict(ck["model"])
    caps = find_captures(a.data, "test")
    seqs = {}
    tot = {p: [torch.zeros(1 + len(REGION_NAMES), dtype=torch.float64), torch.zeros(1 + len(REGION_NAMES), dtype=torch.float64)] for p in PREDS}
    t0 = time.time()
    for cap in caps:
        ds = Triplets([cap], crop=0, stride=1)
        acc = {p: [torch.zeros(1 + len(REGION_NAMES), dtype=torch.float64), torch.zeros(1 + len(REGION_NAMES), dtype=torch.float64)] for p in PREDS}
        for n in range(len(ds)):
            b = to_dev({k: v.unsqueeze(0) for k, v in ds[n].items()}, dev)
            w0, w1 = warp_inputs(b["f0"], b["f1"], b["p0"], b["p1"])
            out = {"model": model(b["f0"], b["f1"], b["p0"], b["p1"]), "mv_warp_blend": 0.5 * (w0 + w1),
                   "blend": 0.5 * (b["f0"] + b["f1"]), "repeat": b["f0"]}
            for p in PREDS:
                s, c = psnr_sums(out[p], b["ft"], b["region"]); acc[p][0] += s; acc[p][1] += c
            if n % 25 == 0: print(f"\r{os.path.basename(os.path.dirname(cap)) or cap}: {n + 1}/{len(ds)}  {time.time() - t0:.0f} s", end="", flush=True)
        name = os.path.basename(os.path.dirname(os.path.normpath(cap)))
        seqs[name] = {"triplets": len(ds), "regions": ["whole"] + REGION_NAMES,
                      "se_sum": {p: acc[p][0].tolist() for p in PREDS}, "px": acc[PREDS[0]][1].tolist(),
                      "psnr": {p: dict(zip(["whole"] + REGION_NAMES, to_psnr(*acc[p]))) for p in PREDS}}
        for p in PREDS: tot[p][0] += acc[p][0]; tot[p][1] += acc[p][1]
    print()
    table = {p: dict(zip(["whole"] + REGION_NAMES, to_psnr(*tot[p]))) for p in PREDS}
    manifest = os.path.join(a.data, "manifest.json")
    res = {"what": "Table 8 regenerated (AS13)", "checkpoint": {"path": "runs/pilot/best.pt", "sha256": sha256(ckp),
           "iters": ck.get("iter") or ck.get("iters"), "args": ck["args"]},
           "data": {"manifest_sha256": sha256(manifest) if os.path.exists(manifest) else None,
                    "test_sequences": [os.path.basename(os.path.dirname(os.path.normpath(c))) for c in caps]},
           "device": str(dev), "torch": torch.__version__, "seconds": time.time() - t0,
           "table8": table, "sequences": seqs}
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(res, open(a.out, "w"), indent=1)
    stored = os.path.join(a.run, "metrics.json")
    if os.path.exists(stored):
        old = json.load(open(stored))["test"]
        print("region       " + "".join(f"{p:>16}" for p in PREDS) + "   (stored metrics.json in brackets)")
        for r in ["whole"] + REGION_NAMES:
            print(f"{r:<12} " + "".join(f"{table[p][r]:>8.2f} [{old.get(p, {}).get(r, float('nan')):5.2f}]" for p in PREDS))
    print(f"-> {a.out}")


if __name__ == "__main__":
    main()
