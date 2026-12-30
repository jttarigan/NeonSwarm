"""Exports the NPU part of a trained run for the phones.  python -m nsfg.export --run runs/pilot [--h 1280 --w 720]

On the device the split of labour is: GPU shader = engine-mv warp of both frames (+ masks) and the final
`mask*w0 + (1-mask)*w1 + residual`; NPU = the convolution-only FusionCore below, which takes the concatenated
input planes as ONE image tensor and returns 4 channels (blend-mask logit + RGB residual).  Written to runs/<name>/:
  fusion_core.onnx         opset 18, input x [1,C,H,W] float, output y [1,4,H,W]  (reference / NNAPI via converters)
  fusion_core.mlpackage    Core ML, fp16, iOS 17+, the convolutions only: x float16 [1,C*s*s,H/s,W/s] =
                           pixel_unshuffle(x) (CRD), y [1,4*s*s,H/s,W/s] before pixel_shuffle; the app's shaders do
                           both rearrangements, as on Android (inside the model they cost a third of its Neural
                           Engine time; FrameGenerator.swift still runs an older [1,C,H,W] export)
  fusion_core.json + .bin  layer manifest + fp16 weights in NNAPI order (filter [out,kh,kw,in], NHWC) for building
                           the graph directly with the NNAPI C API on Android (no converter on the phone); "contract"
                           holds the machine-readable input contract the runtimes build their input tensor from
  fusion_core_testvec.bin  a small x → y test vector (numpy replay of the manifest) for the C++ host test
  fusion_core.md           the input channel contract for the shader
All three are checked against PyTorch on the same random input. Deploy a run to the apps with tools/deploy_fg_model.sh."""
import argparse, json, os, struct, time
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from .model import FusionNet


class FusionCore(nn.Module):
    """The NPU-resident part of FusionNet: space-to-depth → 1x1 conv+relu → depth x (3x3 conv+relu, residual add)
    → 1x1 conv → depth-to-space. Input x = cat(planes) as the shader lays them out (see channel_contract)."""
    def __init__(self, net: FusionNet):
        super().__init__()
        self.scale, self.inp, self.body, self.out = net.scale, net.inp, net.body, net.out
        self.cin = net.inp.in_channels // (net.scale * net.scale)
        self.contract = channel_contract(net)

    def forward(self, x):
        y = F.pixel_unshuffle(x, self.scale)
        y = F.relu(self.inp(y))
        for conv in self.body: y = y + F.relu(conv(y))
        return F.pixel_shuffle(self.out(y), self.scale)


class FusionConvs(nn.Module):
    """FusionCore without its space-to-depth / depth-to-space: what the Core ML export runs on the Neural Engine."""
    def __init__(self, core: FusionCore):
        super().__init__()
        self.inp, self.body, self.out = core.inp, core.body, core.out

    def forward(self, x):
        y = F.relu(self.inp(x))
        for conv in self.body: y = y + F.relu(conv(y))
        return self.out(y)


def channel_contract(net):
    c = [("f0", 3, "rendered frame t-1, RGB 0..1 (as presented)"), ("f1", 3, "rendered frame t+1")]
    if net.use_mv: c += [("w0", 3, "f0 warped to t with -mv0 (backward warp, border clamp)"), ("w1", 3, "f1 warped to t with +mv1")]
    lo, hi = (2 if net.use_masks else 6), (8 if net.use_aux else 6)
    names = ["born", "dying", "particle", "solid", "youth", "doom"][lo - 2:hi - 2]
    if names:
        c += [("m0", len(names), f"planes {names} of frame t-1" + (", warped like f0" if net.use_mv else "")),
              ("m1", len(names), f"planes {names} of frame t+1" + (", warped like f1" if net.use_mv else ""))]
    if net.use_fwd:
        c += [("fw0", 4 + len(names), f"f0 + planes {names} forward-warped (splatted) by +mv0 to t: RGB, coverage, planes; holes = 0"),
              ("fw1", 4 + len(names), f"f1 + planes {names} forward-warped by -mv1 to t: RGB, coverage, planes")]
    return c


def load_run(run, dev="cpu"):
    ck = torch.load(os.path.join(run, "best.pt"), map_location=dev)
    a = ck["args"]
    net = FusionNet.from_args(a)
    net.load_state_dict(ck["model"]); net.eval()
    return net, a


def contract_json(net, ra, core):
    """Machine-readable input contract: what the runtime shaders must build, channel by channel."""
    lo, hi = (2 if net.use_masks else 6), (8 if net.use_aux else 6)
    groups, off = [], 0
    for n, c, _ in core.contract:
        groups.append({"name": n, "offset": off, "channels": c}); off += c
    return {"version": 1, "use_mv": net.use_mv, "use_masks": net.use_masks, "use_aux": net.use_aux, "use_fwd": net.use_fwd,
            "fuse_down": net.fuse_down,
            "fuse": "fuse_down > 1: the NPU tensors are at (H/fuse_down, W/fuse_down): x = avg_pool2d(full-res input stack, fuse_down) "
                    "(every channel averaged over the fuse_down² pixels, after warping), y upsampled to full resolution with "
                    "interpolate(bilinear, align_corners=False) before the recombination; the manifest's shapes are the core's",
            "planes": ["born", "dying", "particle", "solid", "youth", "doom"][lo - 2:hi - 2], "groups": groups,
            "born_window": float(ra.get("born_window", 1.0)), "life_s": 3.0, "tick_s": 1.0 / 60.0,
            "frames": "LDR RGB 0..1 exactly as presented (tonemap 1-exp(-c*exposure), 8-bit quantised), t-1 and t+1 around the generated tick t",
            "mv": "engine motion vector of the frame in px per 60 Hz tick (+y down): object = velocity*tick - camera delta over the last tick; "
                  "background (class 0) = the camera delta alone: (-dx, +dy) * px_per_unit",
            "plane_rules": {"born": "class>0 and age_s < born_window*tick_s", "dying": "class>0 and 0 < remaining_s <= 2*tick_s",
                            "particle": "class == 1", "solid": "class >= 2", "youth": "class>0 ? 1-clamp(age_s/life_s) : 0",
                            "doom": "class>0 and remaining_s >= 0 ? 1-clamp(remaining_s/life_s) : 0"},
            "warp": "w0/m0 = bilinear backward warp of frame t-1 (and its planes) with -mv0 sampled at the target pixel, w1/m1 = frame t+1 with +mv1; border clamp (grid_sample align_corners=False)",
            "output": "y[0] = blend-mask logit m: frame = clamp(sigmoid(m)*w0 + (1-sigmoid(m))*w1 + y[1..3], 0, 1)"}


def write_nnapi_blob(core, path_json, path_bin, h, w, contract=None):
    """Layer manifest + fp16 weights. Activations are NHWC (NNAPI's default); filters [out, kh, kw, in]."""
    layers, blob = [], bytearray()
    def add(name, t):
        arr = t.detach().cpu().numpy().astype(np.float16)
        off = len(blob); blob.extend(arr.tobytes())
        return {"name": name, "offset": off, "shape": list(arr.shape), "dtype": "float16"}
    s = core.scale
    layers.append({"op": "SPACE_TO_DEPTH", "block": s, "order": "CRD", "in": [1, h, w, core.cin], "out": [1, h // s, w // s, core.cin * s * s]})
    def conv(name, c, relu, residual):
        wt = c.weight.permute(0, 2, 3, 1)      # [out, kh, kw, in]
        layers.append({"op": "CONV_2D", "name": name, "kernel": list(c.kernel_size), "padding": "SAME" if c.kernel_size[0] == 3 else "VALID",
                       "fused_relu": relu, "residual_add_input": residual, "filter": add(name + ".w", wt), "bias": add(name + ".b", c.bias)})
    conv("inp", core.inp, True, False)
    for i, c in enumerate(core.body): conv(f"body{i}", c, True, True)
    conv("out", core.out, False, False)
    layers.append({"op": "DEPTH_TO_SPACE", "block": s, "order": "CRD", "out": [1, h, w, 4]})
    man = {"format": "neonswarm-fusion-core-v1", "input": {"shape_nhwc": [1, h, w, core.cin], "dtype": "float16", "channels": core.contract},
           "output": {"shape_nhwc": [1, h, w, 4], "channels": ["mask_logit (sigmoid → blend weight of w0)", "residual_r", "residual_g", "residual_b"]},
           "note": "SPACE_TO_DEPTH/DEPTH_TO_SPACE here are PyTorch pixel_unshuffle/pixel_shuffle: CRD channel order, "
                   "s2d channel = c*block*block + dy*block + dx. NNAPI's (and TensorFlow's) ops use DCR order ((dy*block+dx)*C + c), "
                   "so they must NOT be mapped 1:1 — the Android runtime does both rearrangements in its shaders and the NNAPI graph "
                   "is the convolutions only (CONV_2D + ADD).",
           "layers": layers, "weights_file": os.path.basename(path_bin), "weights_bytes": len(blob)}
    if contract: man["contract"] = contract
    json.dump(man, open(path_json, "w"), indent=1); open(path_bin, "wb").write(blob)
    return man


def check_nnapi_blob(core, man, blob, x):
    """Re-runs the manifest with numpy (NHWC, fp16 weights, fp32 math) to prove the blob + op list are faithful."""
    def get(e): return np.frombuffer(blob[e["offset"]:e["offset"] + 2 * int(np.prod(e["shape"]))], dtype=np.float16).reshape(e["shape"]).astype(np.float32)
    y = x.numpy().transpose(0, 2, 3, 1)                             # NHWC
    for L in man["layers"]:
        if L["op"] == "SPACE_TO_DEPTH":
            b = L["block"]; n, hh, ww, c = y.shape
            y = y.reshape(n, hh // b, b, ww // b, b, c).transpose(0, 1, 3, 5, 2, 4).reshape(n, hh // b, ww // b, c * b * b)   # CRD order
        elif L["op"] == "DEPTH_TO_SPACE":
            b = L["block"]; n, hh, ww, c = y.shape
            y = y.reshape(n, hh, ww, c // (b * b), b, b).transpose(0, 1, 4, 2, 5, 3).reshape(n, hh * b, ww * b, c // (b * b))
        else:
            wt, bias = get(L["filter"]), get(L["bias"]); k = L["kernel"][0]; p = k // 2
            t = torch.from_numpy(y).permute(0, 3, 1, 2)
            z = F.conv2d(t, torch.from_numpy(wt).permute(0, 3, 1, 2), torch.from_numpy(bias), padding=p)
            if L["fused_relu"]: z = F.relu(z)
            if L["residual_add_input"]: z = z + t
            y = z.permute(0, 2, 3, 1).numpy()
    return torch.from_numpy(y.transpose(0, 3, 1, 2).copy())


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", default="runs/pilot"); ap.add_argument("--h", type=int, default=1280); ap.add_argument("--w", type=int, default=720)
    ap.add_argument("--bench", type=int, default=5, help="Core ML timing iterations on this Mac (0 = skip)")
    a = ap.parse_args()
    torch.set_num_threads(1)
    net, ra = load_run(a.run)
    core = FusionCore(net).eval()
    fd = net.fuse_down                 # the NPU part runs at (h/fd, w/fd); the shaders average the inputs, upsample y
    assert a.h % (fd * core.scale) == 0 and a.w % (fd * core.scale) == 0, f"{a.w}x{a.h} not divisible by fuse_down*scale={fd * core.scale}"
    hc, wc = a.h // fd, a.w // fd
    x = torch.rand(1, core.cin, hc, wc)
    with torch.no_grad(): ref = core(x)
    print(f"{a.run}: FusionCore cin={core.cin} → 4, frame {a.w}x{a.h}, core {wc}x{hc} (width {net.width}, depth {net.depth}, block {core.scale}, "
          f"fuse_down {fd}), {net.gmac(a.h, a.w):.2f} GMAC, {sum(p.numel() for p in core.parameters())/1e3:.1f}k params")
    # equivalence with the full net: feed it the same tensors the shader would build
    with torch.no_grad():
        f0, f1, p0, p1 = torch.rand(1, 3, 64, 64), torch.rand(1, 3, 64, 64), torch.rand(1, 8, 64, 64) * 0.5, torch.rand(1, 8, 64, 64) * 0.5
        from .model import warp_inputs, warp
        parts = [f0, f1]
        if net.use_mv:
            w0, w1 = warp_inputs(f0, f1, p0, p1); parts += [w0, w1]; base0, base1 = w0, w1
        else: base0, base1 = f0, f1
        lo, hi = (2 if net.use_masks else 6), (8 if net.use_aux else 6)
        if hi > lo:
            m0, m1 = p0[:, lo:hi], p1[:, lo:hi]
            if net.use_mv: m0, m1 = warp(m0, -p0[:, 0:2]), warp(m1, p1[:, 0:2])
            parts += [m0, m1]
        if net.use_fwd:
            from .model import splat
            parts += [splat(torch.cat([f0, p0[:, lo:hi]], 1), p0[:, 0:2]), splat(torch.cat([f1, p1[:, lo:hi]], 1), -p1[:, 0:2])]
        xin = torch.cat(parts, 1)
        y = core(F.avg_pool2d(xin, fd) if fd > 1 else xin)
        if fd > 1: y = F.interpolate(y, scale_factor=fd, mode="bilinear", align_corners=False)
        recon = (torch.sigmoid(y[:, 0:1]) * base0 + (1 - torch.sigmoid(y[:, 0:1])) * base1 + y[:, 1:4]).clamp(0, 1)
        print(f"shader-side recombination == FusionNet: max |diff| {(recon - net(f0, f1, p0, p1)).abs().max():.2e}")

    md = [f"# FusionCore input contract ({os.path.basename(a.run)})", "", f"x: [1, {core.cin}, H, W] float, channels in order (the Core ML model takes it space-to-depth, CRD, as "
          f"[1, {core.cin * core.scale ** 2}, H/{core.scale}, W/{core.scale}] float16):", ""]
    off = 0
    for n, c, d in core.contract: md.append(f"- `{off}..{off + c - 1}` **{n}** ({c}): {d}"); off += c
    md += ["", f"y: [1, 4, H, W]: `0` blend-mask logit (sigmoid → weight of w0, 1-weight of w1), `1..3` RGB residual "
           f"(Core ML: [1, {4 * core.scale ** 2}, H/{core.scale}, W/{core.scale}] before depth-to-space).",
           "Output frame = clamp(mask*w0 + (1-mask)*w1 + residual, 0, 1) — done in the present shader, not on the NPU.",
           f"Trained flags: {json.dumps({k: ra[k] for k in ('no_mv', 'no_masks') if k in ra} | {k: ra[k] for k in ('born_window', 'aux_planes', 'fwd_warp') if k in ra})}",
           "Plane rules, motion-vector units and warp convention: `contract` in fusion_core.json."]
    # 720x1280 → fusion_core.*; any other frame size → fusion_core_<W>x<H>.* (heavy scenes at native resolution: iOS
    # picks the Core ML model of its render size; NNAPI builds its graph for any size from the same weights)
    stem = "fusion_core" if (a.w, a.h) == (720, 1280) else f"fusion_core_{a.w}x{a.h}"
    open(os.path.join(a.run, stem + ".md"), "w").write("\n".join(md) + "\n")

    onnx_path = os.path.join(a.run, stem + ".onnx")
    torch.onnx.export(core, (x,), onnx_path, input_names=["x"], output_names=["y"], opset_version=18, dynamo=True, external_data=False)
    try:
        import onnxruntime as ort
        o = ort.InferenceSession(onnx_path).run(None, {"x": x.numpy()})[0]
        print(f"onnx: max |diff| vs torch {np.abs(o - ref.numpy()).max():.2e}")
    except ImportError:
        import onnx; onnx.checker.check_model(onnx.load(onnx_path)); print("onnx: checker OK (onnxruntime not installed, no numeric check)")

    man = write_nnapi_blob(core, os.path.join(a.run, stem + ".json"), os.path.join(a.run, stem + ".bin"), hc, wc,
                           contract=contract_json(net, ra, core))
    blob = open(os.path.join(a.run, stem + ".bin"), "rb").read()
    xs = x[:, :, :256, :256]
    with torch.no_grad(): d = (check_nnapi_blob(core, man, blob, xs) - core(xs)).abs().max().item()
    print(f"nnapi blob: {len(man['layers'])} layers, {man['weights_bytes']/1024:.0f} KB fp16 weights, numpy replay max |diff| {d:.2e}")
    # Test vector for runtime/tests/fusion_core_test.cpp: x [1,C,32,48] fp32 NCHW → y = numpy replay (fp16 weights, fp32 math).
    g = torch.Generator().manual_seed(7)
    xt = torch.rand(1, core.cin, 32, 48, generator=g)
    yt = check_nnapi_blob(core, man, blob, xt)
    with open(os.path.join(a.run, stem + "_testvec.bin"), "wb") as f:
        f.write(b"NSFGTV01" + struct.pack("<III", core.cin, 32, 48))
        f.write(xt.numpy().astype("<f4").tobytes()); f.write(yt.numpy().astype("<f4").tobytes())
    print(f"test vector: x [1,{core.cin},32,48] → y [1,4,32,48] written")

    try:
        import coremltools as ct
        xs = F.pixel_unshuffle(x, core.scale)
        traced = torch.jit.trace(FusionConvs(core).eval(), xs)
        ml = ct.convert(traced, inputs=[ct.TensorType(name="x", shape=xs.shape, dtype=np.float16)], outputs=[ct.TensorType(name="y", dtype=np.float16)],
                        minimum_deployment_target=ct.target.iOS17, compute_precision=ct.precision.FLOAT16, compute_units=ct.ComputeUnit.ALL, convert_to="mlprogram")
        ml.short_description = f"NeonSwarm FusionCore ({os.path.basename(a.run)}): NPU part of the sim-aware frame interpolator"
        mlp = os.path.join(a.run, stem + ".mlpackage"); ml.save(mlp)
        y = F.pixel_shuffle(torch.from_numpy(ml.predict({"x": xs.numpy().astype(np.float16)})["y"].astype(np.float32)), core.scale)
        print(f"coreml: saved {mlp} (x {list(xs.shape)}, space-to-depth in the app's shaders); max |diff| vs torch (fp16) {(y - ref).abs().max():.2e}")
        if a.bench:
            xin = {"x": xs.numpy().astype(np.float16)}
            for unit, name in ((ct.ComputeUnit.CPU_AND_NE, "CPU+ANE"), (ct.ComputeUnit.ALL, "ALL"), (ct.ComputeUnit.CPU_AND_GPU, "CPU+GPU")):
                m2 = ct.models.MLModel(mlp, compute_units=unit); m2.predict(xin)
                t0 = time.time()
                for _ in range(a.bench): m2.predict(xin)
                print(f"coreml on this Mac, {name}: {(time.time() - t0) / a.bench * 1e3:.1f} ms per {a.h}x{a.w} frame (incl. Python I/O overhead)")
    except ImportError:
        print("coremltools not installed → no .mlpackage")


if __name__ == "__main__":
    main()
