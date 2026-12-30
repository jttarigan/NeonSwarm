"""Simulation-aware interpolator, pilot v0.

Split of labour that matches the phones: the GPU warps both rendered frames to the target time with the
ENGINE's motion vectors (a cheap shader; grid_sample here), and a small convolution-only network — the
part meant for the NPU — fuses the two warped frames using the birth/death/class masks and outputs a
blend mask plus an RGB residual. Convolution-only matters: NNAPI / Core ML accelerators run it without
CPU fallbacks. Budget: ~3.7 GMAC per 720x1280 frame ran in 4.25 ms on the Poco X6 Pro's APU (2026-09-01).
"""
import torch
import torch.nn as nn
import torch.nn.functional as F


def warp(img, flow):
    """Backward warp: out(q) = img(q + flow(q)); flow in pixels [B,2,H,W], border clamp."""
    b, _, h, w = img.shape
    ys, xs = torch.meshgrid(torch.arange(h, device=img.device, dtype=img.dtype),
                            torch.arange(w, device=img.device, dtype=img.dtype), indexing="ij")
    gx = (xs + flow[:, 0] + 0.5) / w * 2 - 1
    gy = (ys + flow[:, 1] + 0.5) / h * 2 - 1
    return F.grid_sample(img, torch.stack([gx, gy], dim=-1), mode="bilinear", padding_mode="border", align_corners=False)


def warp_inputs(f0, f1, p0, p1):
    """Both frames moved to the target time with engine motion vectors (constant velocity over one tick).
    mv = displacement since the previous 60 Hz frame. An object seen at p in frame t+1 was at p - mv1 at t, so
    target pixel q reads f1 at q + mv1(q); an object at p in t-1 is at p + mv0 at t, so q reads f0 at q - mv0(q).
    (The flow is sampled at q instead of the unknown source position — the usual first-order approximation.)"""
    return warp(f0, -p0[:, 0:2]), warp(f1, p1[:, 0:2])


def splat(img, flow, eps=1e-3, floor=0.05):
    """Forward warp: every source pixel p is scattered (bilinearly, 4 taps) to p + flow(p). Where several sources
    land, the brighter one wins (importance = luminance + floor, a softmax-splatting stand-in), so a bright neon
    particle moving onto dark background is not averaged away by the background pixel that stays put.
    img[:, :3] must be RGB (the importance source); extra channels ride along with the same weights.
    Returns [B,C+1,H,W]: the splatted channels (holes = 0) plus a coverage channel (0 = hole, 1 = filled).
    Unlike the backward warp, this places an object that exists in only ONE input frame exactly where its own
    motion vector says it is at the target time — the failure mode of born pixels (nsfg.diagnose). Not
    differentiated; on the phone it is a scatter / point-sprite pass next to the backward-warp shader."""
    with torch.no_grad():
        b, c, h, w = img.shape
        ys, xs = torch.meshgrid(torch.arange(h, device=img.device, dtype=img.dtype),
                                torch.arange(w, device=img.device, dtype=img.dtype), indexing="ij")
        dx, dy = xs + flow[:, 0], ys + flow[:, 1]                                   # [B,H,W] destination
        x0, y0 = dx.floor(), dy.floor()
        fx, fy = dx - x0, dy - y0
        imp = (img[:, :3].mean(1) + floor).reshape(b, 1, h * w)                     # [B,1,HW] importance
        src = torch.cat([img, torch.ones_like(img[:, :1])], 1).reshape(b, c + 1, h * w)   # channels + coverage
        acc = torch.zeros(b, c + 2, h * w, device=img.device, dtype=img.dtype)      # + importance sum
        for ox, oy, wt in ((0, 0, (1 - fx) * (1 - fy)), (1, 0, fx * (1 - fy)), (0, 1, (1 - fx) * fy), (1, 1, fx * fy)):
            tx, ty = x0 + ox, y0 + oy
            ok = (tx >= 0) & (tx < w) & (ty >= 0) & (ty < h)
            wt = (wt * ok).reshape(b, 1, h * w)
            idx = (ty.clamp(0, h - 1) * w + tx.clamp(0, w - 1)).long().reshape(b, 1, h * w).expand(b, c + 2, h * w)
            acc.scatter_add_(2, idx, torch.cat([src[:, :c] * wt * imp, src[:, c:] * wt, wt * imp], 1))
        acc = acc.reshape(b, c + 2, h, w)
        cov, isum = acc[:, c:c + 1], acc[:, c + 1:]
        return torch.cat([acc[:, :c] / isum.clamp(min=eps) * (cov > eps), cov.clamp(max=1)], 1)


class FusionNet(nn.Module):
    N_PLANES = 8   # channels of data.planes(); p0/p1 always carry all of them, the flags choose what is used

    def __init__(self, use_mv=True, use_masks=True, use_aux=False, use_fwd=False, width=32, depth=5, scale=4, fuse_down=1):
        """width/depth = channels/3x3 blocks of the NPU part; scale = its space-to-depth block; fuse_down = run the NPU
        part at 1/fuse_down resolution (inputs averaged over fuse_down² pixels, mask + residual upsampled bilinearly;
        the warps and the recombination stay at full resolution). Cost knobs for the phones (nsfg.cost_sweep)."""
        super().__init__()
        self.use_mv, self.use_masks, self.use_aux, self.use_fwd, self.scale = use_mv, use_masks, use_aux, use_fwd, scale
        self.width, self.depth, self.fuse_down = width, depth, fuse_down
        self.n_planes = (4 if use_masks else 0) + (2 if use_aux else 0)
        cin = 6 + (6 if use_mv else 0) + 2 * self.n_planes                       # raw pair + warped pair + planes per input frame
        if use_fwd: cin += 2 * (4 + self.n_planes)                                # + forward-warped RGB, coverage, planes per frame
        self.inp = nn.Conv2d(cin * scale * scale, width, 1)
        self.body = nn.ModuleList([nn.Conv2d(width, width, 3, padding=1) for _ in range(depth)])
        self.out = nn.Conv2d(width, 4 * scale * scale, 1)
        nn.init.zeros_(self.out.weight); nn.init.zeros_(self.out.bias)   # starts as the plain 50/50 blend

    def forward(self, f0, f1, p0, p1):
        """f0,f1: [B,3,H,W] in 0..1; p0,p1: planes from data.planes. Returns the predicted middle frame."""
        if self.use_mv:
            w0, w1 = warp_inputs(f0, f1, p0, p1)
            base0, base1 = w0, w1
        else:
            base0, base1 = f0, f1
        x = [f0, f1] + ([base0, base1] if self.use_mv else [])
        lo, hi = (2 if self.use_masks else 6), (8 if self.use_aux else 6)
        if hi > lo:
            m0, m1 = p0[:, lo:hi], p1[:, lo:hi]
            if self.use_mv: m0, m1 = warp(m0, -p0[:, 0:2]), warp(m1, p1[:, 0:2])
            x += [m0, m1]
        if self.use_fwd:   # object at p in t-1 is at p+mv0 at t; object at p in t+1 was at p-mv1 at t
            x += [splat(torch.cat([f0, p0[:, lo:hi]], 1), p0[:, 0:2]), splat(torch.cat([f1, p1[:, lo:hi]], 1), -p1[:, 0:2])]
        x = torch.cat(x, 1)
        if self.fuse_down > 1: x = F.avg_pool2d(x, self.fuse_down)
        y = F.pixel_unshuffle(x, self.scale)
        y = F.relu(self.inp(y))
        for conv in self.body: y = y + F.relu(conv(y))
        y = F.pixel_shuffle(self.out(y), self.scale)
        if self.fuse_down > 1: y = F.interpolate(y, scale_factor=self.fuse_down, mode="bilinear", align_corners=False)
        mask = torch.sigmoid(y[:, 0:1])
        return (mask * base0 + (1 - mask) * base1 + y[:, 1:4]).clamp(0, 1)

    @classmethod
    def from_args(cls, a):
        """The net a training run was made with; `a` = argparse namespace or the args dict in best.pt / metrics.json."""
        g = (lambda k, d: a.get(k, d)) if isinstance(a, dict) else (lambda k, d: getattr(a, k, d))
        return cls(use_mv=not g("no_mv", False), use_masks=not g("no_masks", False), use_aux=g("aux_planes", False),
                   use_fwd=g("fwd_warp", False), width=g("width", 32), depth=g("depth", 5), scale=g("scale", 4),
                   fuse_down=g("fuse_down", 1))

    def gmac(self, h=1280, w=720):
        """Multiply-accumulates of the convolutional part for one frame, in 1e9 (what the NPU would run)."""
        px = (h // (self.scale * self.fuse_down)) * (w // (self.scale * self.fuse_down))
        macs = sum(c.in_channels * c.out_channels * c.kernel_size[0] * c.kernel_size[1] for c in [self.inp, *self.body, self.out])
        return macs * px / 1e9
