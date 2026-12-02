"""Trains and evaluates the pilot interpolator.  python -m nsfg.train --data data/pilot-v0 --name pilot
Everything lands in runs/<name>/: log.csv, best.pt, last.pt (resume), metrics.json, model.onnx."""
import argparse, csv, json, os, platform, sys, time
import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader
from .data import Triplets, find_captures, collate_crops, REGION_NAMES
from .model import FusionNet, warp_inputs
from .metrics import psnr_sums, to_psnr


class Tee:
    """Mirrors console output into a log file (NSFG_LOG=path): the console keeps its live progress line,
    the file gets one line per progress update."""
    def __init__(self, stream, path):
        self.s, self.f = stream, open(path, "a", buffering=1, encoding="utf-8", errors="replace")
    def write(self, t):
        self.s.write(t); self.f.write(t.replace("\r", "\n") if "\r" in t else t)
    def flush(self):
        self.s.flush(); self.f.flush()


def pick_device():
    if os.environ.get("NSFG_DEVICE"): return torch.device(os.environ["NSFG_DEVICE"])   # e.g. cpu (MPS lacks border grid_sample)
    if torch.cuda.is_available(): return torch.device("cuda")
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available(): return torch.device("mps")
    return torch.device("cpu")


def to_dev(batch, dev):
    b = {k: v.to(dev, non_blocking=True) for k, v in batch.items()}
    for k in ("f0", "ft", "f1"): b[k] = b[k].float() / 255.0
    return b


@torch.no_grad()
def evaluate(model, loader, dev, max_items=0):
    """PSNR of the model and of the no-learning baselines, whole frame + per region."""
    model.eval()
    names = ["model", "blend", "repeat", "mv_warp_blend"]
    acc = {n: [0, 0] for n in names}
    for n_done, batch in enumerate(loader):
        b = to_dev(batch, dev)
        w0, w1 = warp_inputs(b["f0"], b["f1"], b["p0"], b["p1"])
        preds = {"model": model(b["f0"], b["f1"], b["p0"], b["p1"]), "blend": 0.5 * (b["f0"] + b["f1"]),
                 "repeat": b["f0"], "mv_warp_blend": 0.5 * (w0 + w1)}
        for n in names:
            s, c = psnr_sums(preds[n], b["ft"], b["region"]); acc[n][0] += s; acc[n][1] += c
        if max_items and n_done + 1 >= max_items: break
    model.train()
    return {n: dict(zip(["whole"] + REGION_NAMES, to_psnr(*acc[n]))) for n in names}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", default="data/pilot-v0"); ap.add_argument("--name", default="pilot")
    ap.add_argument("--iters", type=int, default=40000); ap.add_argument("--batch", type=int, default=4, help="triplets per step (x4 crops each)")
    ap.add_argument("--crop", type=int, default=256); ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 4))
    ap.add_argument("--region-weight", type=float, default=4.0, help="extra L1 weight on particle/born/dying pixels")
    ap.add_argument("--no-mv", action="store_true", help="ablation: no engine motion vectors (no warping)")
    ap.add_argument("--no-masks", action="store_true", help="ablation: no birth/death/class masks")
    ap.add_argument("--born-window", type=float, default=1.0, help="input born plane = age < N frame windows (pilot: 1; 2 = absent from the other input frame)")
    ap.add_argument("--aux-planes", action="store_true", help="also feed continuous youth/doom planes (age, remaining lifetime)")
    ap.add_argument("--fwd-warp", action="store_true", help="also feed forward-warped (splatted) frames + planes: places single-frame objects exactly")
    ap.add_argument("--width", type=int, default=32, help="channels of the NPU part (cost knob)")
    ap.add_argument("--depth", type=int, default=5, help="3x3 residual blocks of the NPU part (cost knob)")
    ap.add_argument("--scale", type=int, default=4, help="space-to-depth block of the NPU part (cost knob)")
    ap.add_argument("--fuse-down", type=int, default=1, help="run the NPU part at 1/N resolution (inputs averaged, mask/residual upsampled)")
    ap.add_argument("--born-weight", type=float, default=0.0, help="extra L1 weight on born pixels on top of --region-weight (they are ~0.1 %% of a frame)")
    ap.add_argument("--test-items", type=int, default=0, help="cap the final test evaluation (0 = whole split)")
    ap.add_argument("--val-every", type=int, default=2000); ap.add_argument("--val-items", type=int, default=60)
    ap.add_argument("--smoke", action="store_true", help="2-minute end-to-end check: tiny run, tiny eval")
    a = ap.parse_args()
    if os.environ.get("NSFG_LOG"):
        sys.stdout = Tee(sys.stdout, os.environ["NSFG_LOG"]); sys.stderr = Tee(sys.stderr, os.environ["NSFG_LOG"])
    if a.smoke: a.iters, a.val_every, a.val_items, a.name = 60, 30, 4, a.name + "-smoke"

    dev = pick_device()
    run = os.path.join("runs", a.name); os.makedirs(run, exist_ok=True)
    print(f"device: {dev} ({torch.cuda.get_device_name(0) if dev.type == 'cuda' else platform.processor() or platform.machine()}), torch {torch.__version__}")
    model = FusionNet.from_args(a).to(dev)
    print(f"model: {sum(p.numel() for p in model.parameters()) / 1e3:.1f}k parameters, {model.gmac():.2f} GMAC per 720x1280 frame (NPU budget ~3.7)")
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=a.lr, total_steps=a.iters, pct_start=0.05)
    start, best = 0, -1.0
    last = os.path.join(run, "last.pt")
    if os.path.exists(last):
        ck = torch.load(last, map_location=dev)
        model.load_state_dict(ck["model"]); opt.load_state_dict(ck["opt"]); sched.load_state_dict(ck["sched"]); start, best = ck["iter"], ck["best"]
        print(f"resumed from iteration {start}")

    train = Triplets(find_captures(a.data, "train"), crop=a.crop, born_window=a.born_window)
    val = Triplets(find_captures(a.data, "val"), crop=0, stride=5, born_window=a.born_window)
    test = Triplets(find_captures(a.data, "test"), crop=0, stride=1 if not a.smoke else 60, born_window=a.born_window)
    print(f"data: {len(train)} train / {len(val)} val / {len(test)} test triplets")
    kw = dict(num_workers=a.workers, persistent_workers=a.workers > 0, pin_memory=dev.type == "cuda")
    train_loader = DataLoader(train, batch_size=a.batch, shuffle=True, drop_last=True, collate_fn=collate_crops, **kw)
    val_loader = DataLoader(val, batch_size=1, shuffle=False, **kw)
    use_amp = dev.type == "cuda"
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)

    log_path = os.path.join(run, "log.csv"); new_log = not os.path.exists(log_path)
    log = open(log_path, "a", newline=""); wr = csv.writer(log)
    if new_log: wr.writerow(["iter", "loss", "crops_per_s", "val_whole", "val_particle", "val_born", "val_dying", "val_blend_whole", "val_mvwarp_whole"])
    it, t0, seen = start, time.time(), 0
    model.train()
    while it < a.iters:
        for batch in train_loader:
            b = to_dev(batch, dev)
            with torch.autocast("cuda", dtype=torch.float16, enabled=use_amp):
                pred = model(b["f0"], b["f1"], b["p0"], b["p1"])
            err = (pred.float() - b["ft"]).abs().mean(1, keepdim=True)
            hot = (b["region"][:, 0:1] + b["region"][:, 2:4].sum(1, keepdim=True)).clamp(max=1)   # particle | born | dying
            hot = F.max_pool2d(hot, 5, stride=1, padding=2)                                       # include their glow halo
            weight = 1 + a.region_weight * hot
            if a.born_weight: weight = weight + a.born_weight * F.max_pool2d(b["region"][:, 2:3], 5, stride=1, padding=2)
            loss = (err * weight).mean()
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward(); scaler.step(opt); scaler.update(); sched.step()
            it += 1; seen += b["ft"].shape[0]
            if it % 50 == 0:
                print(f"\riter {it}/{a.iters}  loss {loss.item():.4f}  {seen / (time.time() - t0):.0f} crops/s   ", end="", flush=True)
            if it % a.val_every == 0 or it == a.iters:
                v = evaluate(model, val_loader, dev, a.val_items)
                m = v["model"]
                print(f"\riter {it}: val PSNR whole {m['whole']:.2f} dB (blend {v['blend']['whole']:.2f}, mv-warp {v['mv_warp_blend']['whole']:.2f}) | particle {m['particle']:.2f} born {m['born']:.2f} dying {m['dying']:.2f}")
                wr.writerow([it, f"{loss.item():.5f}", f"{seen / (time.time() - t0):.1f}", m["whole"], m["particle"], m["born"], m["dying"], v["blend"]["whole"], v["mv_warp_blend"]["whole"]]); log.flush()
                score = m["whole"] + m["particle"]
                ck = {"model": model.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(), "iter": it, "best": max(best, score), "args": vars(a)}
                torch.save(ck, last)
                if score > best: best = score; torch.save(ck, os.path.join(run, "best.pt"))
            if it >= a.iters: break

    print("\nfinal evaluation on the test split (benchmark seed 12345) …")
    model.load_state_dict(torch.load(os.path.join(run, "best.pt"), map_location=dev)["model"])
    test_loader = DataLoader(test, batch_size=1, shuffle=False, **kw)
    result = {"args": vars(a), "device": str(dev), "torch": torch.__version__, "gmac": model.gmac(), "iters": it,
              "train_seconds": time.time() - t0, "test": evaluate(model, test_loader, dev, a.test_items)}
    json.dump(result, open(os.path.join(run, "metrics.json"), "w"), indent=2)
    print(f"{'':<16}" + "".join(f"{k:>10}" for k in ["whole"] + REGION_NAMES))
    for n, r in result["test"].items(): print(f"{n:<16}" + "".join(f"{r[k]:>10.2f}" for k in ["whole"] + REGION_NAMES))
    try:
        cpu = FusionNet.from_args(a); cpu.load_state_dict(model.state_dict()); cpu.eval()
        ex = (torch.rand(1, 3, 1280, 720), torch.rand(1, 3, 1280, 720), torch.zeros(1, FusionNet.N_PLANES, 1280, 720), torch.zeros(1, FusionNet.N_PLANES, 1280, 720))
        torch.onnx.export(cpu, ex, os.path.join(run, "model.onnx"), input_names=["f0", "f1", "p0", "p1"], output_names=["frame"], opset_version=18)
        print(f"exported {run}/model.onnx")
    except Exception as e:
        print(f"ONNX export skipped: {e}")
    print(f"done → {run}/metrics.json  (copy the whole runs/{a.name} folder back to the Mac)")


if __name__ == "__main__":
    main()
