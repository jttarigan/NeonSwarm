"""Checks a runtime frame-generation dump against PyTorch and the ground-truth capture.

    python -m nsfg.verify_runtime <fgdump dir> [--run runs/pilot] [--capture <dataset capture dir>]

The apps write the dump with `-fgDumpFrom <tick> -fgDumpCount <n>` (iOS launch arguments; FrameGenerator.writeDump)
or `--ei fgDumpFrom <tick> --ei fgDumpCount <n>` (Android intent extras; VkRenderer::writeDump, x/y NHWC space-to-depth):
per generated frame the presented inputs f0/f1, the planes p0/p1 the prep pass derived, frame t+1's raw aux targets,
the Core ML tensors x/y and the presented generated frame. Stages checked, each on its own inputs:
  planes   p1 == data.planes() rules applied to aux1 (+ the runtime's background motion)
  pack     x  == FusionNet's input built with model.warp() from the dumped f0/f1/p0/p1
  npu      y  == FusionCore(x) in PyTorch (fp32; the runtime runs fp16)
  compose  gen == clamp(sigmoid(y0)*w0 + (1-sigmoid(y0))*w1 + y1..3)
With --capture (a 60 Hz ground-truth capture of the same config, e.g. datasets/pilot-v0/test/CAP-S2P2-MEDIUM-s12345-w5/capture)
it also compares the runtime's f0/f1/planes with the capture's frames at the same ticks, and reports the PSNR of the
presented generated frame against the real frame at the generated tick next to the offline FusionNet on capture inputs.
A MetalFX dump (frameGenMode METALFX, meta.json backend "METALFX": gen + f0/f1 only, no planes or tensors) gets the
--capture part alone: PSNR of the MetalFX frame vs the real frame, next to the offline FusionNet and the blend on the
capture's own frames — the vendor-baseline quality row (2026-10-13).
"""
import argparse, glob, json, os
import numpy as np
import torch
from .data import Capture, planes as capture_planes, PX_PER_UNIT
from .export import FusionCore, load_run
from .model import warp


def load_dump(d):
    m = json.load(open(os.path.join(d, "meta.json")))
    w, h, cin = m["width"], m["height"], m["cin"]
    def raw(name, dtype, shape): return np.fromfile(os.path.join(d, name), dtype=dtype).reshape(shape)
    f0 = raw("f0.rgba8", np.uint8, (h, w, 4))[..., :3].astype(np.float32) / 255
    f1 = raw("f1.rgba8", np.uint8, (h, w, 4))[..., :3].astype(np.float32) / 255
    p0 = raw("p0.f16", np.float16, (h, w, 8)).astype(np.float32)
    p1 = raw("p1.f16", np.float16, (h, w, 8)).astype(np.float32)
    aux_m = raw("aux1_motion.f16", np.float16, (h, w, 4)).astype(np.float32)
    aux_c = raw("aux1_class.f16", np.float16, (h, w, 2)).astype(np.float32)
    h, w = h // m.get("fuseDown", 1), w // m.get("fuseDown", 1)   # x/y are at the core's resolution (contract fuse_down)
    if m.get("xLayout") == "nhwc_s2d_crd":   # Android/NNAPI: [1, H/b, W/b, C*b*b], channel c*b*b + dy*b + dx
        b = m["block"]
        def s2d(name, c): return raw(name, np.float16, (h // b, w // b, c, b, b)).transpose(2, 0, 3, 1, 4).reshape(c, h, w).astype(np.float32)
        x, y = s2d("x.f16", cin), s2d("y.f16", 4)
    elif m.get("xLayout") == "nchw_s2d_crd":  # iOS/Core ML since 2026-10-02: [1, C*b*b, H/b, W/b] with padded rows
        b = m["block"]
        def s2d(name, c, rs): return raw(name, np.float16, (c, b, b, h // b, rs))[..., :w // b].transpose(0, 3, 1, 4, 2).reshape(c, h, w).astype(np.float32)
        x, y = s2d("x.f16", cin, m["xRowStride"]), s2d("y.f16", 4, m["yRowStride"])
    else:                                    # iOS/Core ML, older exports: [1, C, H, W] with padded rows
        x = raw("x.f16", np.float16, (cin, h, m["xRowStride"]))[..., :w].astype(np.float32)
        y = raw("y.f16", np.float16, (4, h, m["yRowStride"]))[..., :w].astype(np.float32)
    gen = raw("gen.rgba8", np.uint8, (m["height"], m["width"], 4))[..., :3].astype(np.float32) / 255
    return m, f0, f1, p0, p1, aux_m, aux_c, x, y, gen


def planes_from_aux(aux_m, aux_c, bg_mv, tick_s, born_window, life_s):
    """data.planes() rules on raw aux targets; returns [H,W,8] in the runtime's plane order."""
    k = np.rint(aux_c[..., 0]); fg = k > 0
    age, rem = aux_m[..., 2], aux_c[..., 1]
    mvx = np.where(fg, aux_m[..., 0], bg_mv[0]); mvy = np.where(fg, aux_m[..., 1], bg_mv[1])
    born = fg & (age < born_window * tick_s)
    dying = fg & (rem > 0) & (rem <= 2 * tick_s)
    youth = np.where(fg, 1 - np.clip(age / life_s, 0, 1), 0)
    doom = np.where(fg & (rem >= 0), 1 - np.clip(rem / life_s, 0, 1), 0)
    return np.stack([mvx, mvy, born, dying, k == 1, k >= 2, youth, doom], -1).astype(np.float32)


def psnr(a, b):
    mse = float(np.mean((a - b) ** 2))
    return 99.0 if mse == 0 else 10 * np.log10(1.0 / mse)


def t(a):  # [H,W,C] → [1,C,H,W]
    return torch.from_numpy(np.ascontiguousarray(a.transpose(2, 0, 1)))[None]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dump", help="fgdump directory (contains gen-XXXXXX/) or one gen-XXXXXX directory")
    ap.add_argument("--run", default="runs/pilot", help="training run whose export the app carries")
    ap.add_argument("--capture", help="60 Hz ground-truth capture directory of the same config")
    a = ap.parse_args()
    dirs = sorted(glob.glob(os.path.join(a.dump, "gen-*"))) or [a.dump]
    net, _ = load_run(a.run)
    core = FusionCore(net).eval()
    ct = json.load(open(os.path.join(a.run, "fusion_core.json")))["contract"]
    plane_idx = [["born", "dying", "particle", "solid", "youth", "doom"].index(p) + 2 for p in ct["planes"]]
    cap = Capture(a.capture) if a.capture else None
    tick_row = {int(r["tick"]): i for i, r in enumerate(cap.rows)} if cap else {}
    worst = {}
    def note(k, v): worst[k] = max(worst.get(k, 0.0), v)
    for d in dirs:
        m = json.load(open(os.path.join(d, "meta.json")))
        if m.get("backend") == "METALFX":
            h, w = m["height"], m["width"]
            # The MetalFX LDR textures use the drawable's pixel format, so the bytes are B,G,R,A despite the .rgba8 name
            # (KS dump 2026-10-17: f0/f1 match the capture exactly only with the swap). A dump that says otherwise wins.
            order = [2, 1, 0] if m.get("channelOrder", "bgra") == "bgra" else [0, 1, 2]
            def rgba(name): return np.fromfile(os.path.join(d, name), dtype=np.uint8).reshape(h, w, 4)[..., order].astype(np.float32) / 255
            gen, f0, f1 = rgba("gen.rgba8"), rgba("f0.rgba8"), rgba("f1.rgba8")
            line = f"{os.path.basename(d)} METALFX ticks {m['tick0']}→{m['generatedTick']}←{m['tick1']}  (no planes/tensors: vendor baseline)"
            if cap and all(tk in tick_row for tk in (m["tick0"], m["tick1"], m["generatedTick"])):
                i0, i1, it = tick_row[m["tick0"]], tick_row[m["tick1"]], tick_row[m["generatedTick"]]
                c0, c1, ct_ = (cap.color(i).astype(np.float32) / 255 for i in (i0, i1, it))
                df0, df1 = float(np.abs(f0 - c0).max()), float(np.abs(f1 - c1).max())
                with torch.no_grad():
                    p0c, p1c = (torch.from_numpy(capture_planes(cap, i))[None] for i in (i0, i1))
                    off = net(t(c0), t(c1), p0c, p1c)[0].numpy().transpose(1, 2, 0)
                line += (f"\n    vs capture: f0 {df0:.1e} f1 {df1:.1e} | PSNR vs real t: MetalFX {psnr(gen, ct_):.2f} dB, "
                         f"offline FusionNet {psnr(off, ct_):.2f} dB, blend {psnr(0.5 * (c0 + c1), ct_):.2f} dB")
                for k, v in (("cap_f0", df0), ("cap_f1", df1)): note(k, v)
            else: line += "  (pass --capture <capture dir of the same config> for the PSNR vs the real frame)"
            print(line); continue
        m, f0, f1, p0, p1, aux_m, aux_c, x, y, gen = load_dump(d)
        # planes: prep pass vs the training rules on the same aux targets
        ref = planes_from_aux(aux_m, aux_c, m["bgMv"], m["tickS"], m["bornWindow"], m["lifeS"])
        dp_mv = float(np.abs(p1[..., :2] - ref[..., :2]).max()); dp_mask = float(np.abs(p1[..., 2:] - ref[..., 2:]).max())
        # pack: FusionNet's input from the dumped frames/planes
        F0, F1, P0, P1 = t(f0), t(f1), t(p0), t(p1)
        parts = [F0, F1]
        if ct["use_mv"]:
            W0, W1 = warp(F0, -P0[:, 0:2]), warp(F1, P1[:, 0:2]); parts += [W0, W1]; B0, B1 = W0, W1
        else: B0, B1 = F0, F1
        if plane_idx:
            M0, M1 = P0[:, plane_idx], P1[:, plane_idx]
            if ct["use_mv"]: M0, M1 = warp(M0, -P0[:, 0:2]), warp(M1, P1[:, 0:2])
            parts += [M0, M1]
        fd = m.get("fuseDown", 1)
        xr = torch.cat(parts, 1)
        if fd > 1: xr = torch.nn.functional.avg_pool2d(xr, fd)
        xr = xr[0].numpy()
        dx = float(np.abs(x - xr).max())
        # npu: FusionCore on the runtime's own x
        with torch.no_grad(): yr = core(torch.from_numpy(x)[None])[0].numpy()
        dy = float(np.abs(y - yr).max()); dy_mean = float(np.abs(y - yr).mean())
        # compose: recombination of the runtime's y (upsampled to full resolution first when the core runs at 1/fd)
        yu = y if fd == 1 else torch.nn.functional.interpolate(torch.from_numpy(y)[None], scale_factor=fd, mode="bilinear", align_corners=False)[0].numpy()
        mask = 1 / (1 + np.exp(-yu[0:1]))
        gr = np.clip(mask * B0[0].numpy() + (1 - mask) * B1[0].numpy() + yu[1:4], 0, 1).transpose(1, 2, 0)
        dg = float(np.abs(gen - gr).max())
        line = (f"{os.path.basename(d)} ticks {m['tick0']}→{m['generatedTick']}←{m['tick1']}  fg {m['fgMs']:.1f} ms | "
                f"planes mv {dp_mv:.1e} masks {dp_mask:.1e} | pack {dx:.1e} | npu max {dy:.1e} mean {dy_mean:.1e} | compose {dg:.1e}")
        for k, v in (("planes_mv", dp_mv), ("planes_masks", dp_mask), ("pack", dx), ("npu", dy), ("compose", dg)): note(k, v)
        if cap and all(tk in tick_row for tk in (m["tick0"], m["tick1"], m["generatedTick"])):
            i0, i1, it = tick_row[m["tick0"]], tick_row[m["tick1"]], tick_row[m["generatedTick"]]
            c0, c1, ct_ = (cap.color(i).astype(np.float32) / 255 for i in (i0, i1, it))
            df0, df1 = float(np.abs(f0 - c0).max()), float(np.abs(f1 - c1).max())
            cp1 = capture_planes(cap, i1).transpose(1, 2, 0)   # [H,W,8], same order
            bx, by = cap.background_mv(i1)
            dcp = float(np.abs(p1 - cp1).max()); dbg = max(abs(m["bgMv"][0] - bx), abs(m["bgMv"][1] - by))
            with torch.no_grad():
                p0c, p1c = (torch.from_numpy(capture_planes(cap, i))[None] for i in (i0, i1))
                off = net(t(c0), t(c1), p0c, p1c)[0].numpy().transpose(1, 2, 0)
            line += (f"\n    vs capture: f0 {df0:.1e} f1 {df1:.1e} planes {dcp:.1e} bgMv {dbg:.1e} | PSNR vs real t: runtime {psnr(gen, ct_):.2f} dB, "
                     f"offline model {psnr(off, ct_):.2f} dB, runtime vs offline {psnr(gen, off):.1f} dB, blend {psnr(0.5 * (c0 + c1), ct_):.2f} dB")
            for k, v in (("cap_f0", df0), ("cap_f1", df1), ("cap_planes", dcp), ("cap_bgmv", dbg)): note(k, v)
        print(line)
    print("worst: " + ", ".join(f"{k} {v:.2e}" for k, v in worst.items()))


if __name__ == "__main__":
    main()
