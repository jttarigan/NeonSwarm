"""Latency sweep of candidate fusion cores on the phones' NPUs — before any of them is trained.

    python -m nsfg.cost_sweep [--out ../build/fg_sweep] [--cin 20] [--sizes 720x1280,1168x2528]

Writes, per candidate (width × depth × block × fuse_down) and frame size, the NPU part exactly as nsfg.export ships
it — Core ML convolutions only on the space-to-depth tensor (`<name>.mlpackage`, + `.mlmodelc` when `xcrun
coremlcompiler` exists) and the NNAPI layer manifest + fp16 weights (`<name>.json/.bin`) — with RANDOM weights:
latency does not depend on the values. `sweep.json` lists every candidate with its GMAC, parameters and tensor
shapes. On the phones: tools/ios_fg_sweep.sh (Core ML: -fgLatencySweep 1) and the Android sweep extra time each
core on its NPU with the app's own zero-copy tensors; the cheapest cores that keep the quality are what
training/run_queue_cost.bat trains. cin 20 = the pilot contract (f0, f1, w0, w1, 4 planes × 2).
"""
import argparse, json, os, shutil, subprocess
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from .model import FusionNet
from .export import FusionCore, FusionConvs, contract_json, write_nnapi_blob

# (width, depth, block, fuse_down): the pilot first, then the cost-queue runs, then a few points that fill the curve.
CANDIDATES = [
    (32, 5, 4, 1),            # pilot, 3.36 GMAC at 720x1280
    (24, 5, 4, 1), (16, 5, 4, 1), (32, 3, 4, 1),
    (32, 5, 8, 1), (64, 3, 8, 1),
    (32, 5, 4, 2), (48, 5, 4, 2), (16, 5, 4, 2),
    (32, 5, 8, 2),
    # after the first iPhone 12 sweep (2026-10-02): more half-resolution widths/depths around the 2.3 ms w48 point
    (24, 5, 4, 2), (40, 5, 4, 2), (64, 5, 4, 2), (48, 3, 4, 2), (64, 3, 4, 2),
]


def candidate(cin, width, depth, scale, fuse_down, seed):
    """FusionCore of a FusionNet whose input has `cin` full-resolution channels, with random (non-zero) weights."""
    torch.manual_seed(seed)
    net = FusionNet(width=width, depth=depth, scale=scale, fuse_down=fuse_down)
    net.inp = nn.Conv2d(cin * scale * scale, width, 1)        # the contract's channel count, whatever the flags say
    nn.init.normal_(net.out.weight, std=0.02); nn.init.normal_(net.out.bias, std=0.02)
    core = FusionCore(net).eval()
    return net, core


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="../build/fg_sweep")
    ap.add_argument("--cin", type=int, default=20)
    ap.add_argument("--sizes", default="720x1280,1168x2528", help="frame sizes WxH (each must divide by block*fuse_down)")
    a = ap.parse_args()
    import coremltools as ct
    os.makedirs(a.out, exist_ok=True)
    have_compiler = shutil.which("xcrun") is not None
    rows = []
    for size in a.sizes.split(","):
        w, h = (int(v) for v in size.lower().split("x"))
        for i, (width, depth, scale, fd) in enumerate(CANDIDATES):
            if h % (scale * fd) or w % (scale * fd): print(f"skip {width}/{depth}/{scale}/{fd} at {w}x{h}: not divisible"); continue
            name = f"fc_w{width}_d{depth}_b{scale}_f{fd}_{w}x{h}"
            net, core = candidate(a.cin, width, depth, scale, fd, seed=i)
            hc, wc = h // fd, w // fd
            xs = torch.rand(1, a.cin * scale * scale, hc // scale, wc // scale)
            traced = torch.jit.trace(FusionConvs(core).eval(), xs)
            ml = ct.convert(traced, inputs=[ct.TensorType(name="x", shape=xs.shape, dtype=np.float16)], outputs=[ct.TensorType(name="y", dtype=np.float16)],
                            minimum_deployment_target=ct.target.iOS17, compute_precision=ct.precision.FLOAT16, convert_to="mlprogram")
            ml.short_description = f"NeonSwarm cost sweep {name} (random weights)"
            pkg = os.path.join(a.out, name + ".mlpackage"); shutil.rmtree(pkg, ignore_errors=True); ml.save(pkg)
            if have_compiler:
                subprocess.run(["xcrun", "coremlcompiler", "compile", pkg, a.out], check=True, stdout=subprocess.DEVNULL)
            write_nnapi_blob(core, os.path.join(a.out, name + ".json"), os.path.join(a.out, name + ".bin"), hc, wc,
                             contract=contract_json(net, {}, core))   # the pilot's contract (the C++ loader requires one)
            rows.append({"name": name, "width": width, "depth": depth, "block": scale, "fuse_down": fd, "frame": [w, h], "core": [wc, hc],
                         "gmac": round(net.gmac(h, w), 4), "params": sum(p.numel() for p in core.parameters()),
                         "x": list(xs.shape), "y": [1, 4 * scale * scale, hc // scale, wc // scale],
                         "packWritesMB": round(a.cin * hc * wc * 2 / 1e6, 2)})
            print(f"{name}: {rows[-1]['gmac']:.2f} GMAC, core {wc}x{hc}, x {rows[-1]['x']}")
    json.dump({"format": "neonswarm-fg-sweep-v1", "cin": a.cin, "weights": "random (latency only)", "candidates": rows},
              open(os.path.join(a.out, "sweep.json"), "w"), indent=1)
    print(f"{len(rows)} candidates → {a.out}/sweep.json")


if __name__ == "__main__":
    main()
