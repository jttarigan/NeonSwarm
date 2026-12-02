#!/usr/bin/env python3
"""Offline helpers for ground-truth captures written by the app.

  capture_tools.py verify   <capture_dir>          # structural check, std-lib only
  capture_tools.py split    <capture_dir> [N=2]    # list input/target frames for N-x interpolation (std-lib)
  capture_tools.py stats    <capture_dir>          # aux statistics + trivial baselines (needs numpy, pillow)

Baselines reported by `stats` (lower bounds any interpolator must beat):
  repeat   — predict F(t) = F(t-1)
  blend    — predict F(t) = 0.5 * (F(t-1) + F(t+1))
PSNR is computed on 8-bit RGB exactly as stored; nothing is re-tonemapped.
"""
import csv, json, os, struct, sys, zlib

def load_index(d):
    with open(os.path.join(d, 'index.csv')) as f:
        return list(csv.DictReader(f))

def png_size(path):
    with open(path, 'rb') as f:
        sig = f.read(8); assert sig == b'\x89PNG\r\n\x1a\n', 'not a PNG'
        f.read(4); assert f.read(4) == b'IHDR'
        w, h = struct.unpack('>II', f.read(8))
    return w, h

def read_aux_raw(path):
    with open(path, 'rb') as f:
        return zlib.decompress(f.read(), -15)

def class_bpp(meta):
    """Bytes per pixel of the class plane: 2 in format_version 1 (object_class), 4 from version 2 (+ remaining_s)."""
    return next(p['bytes_per_pixel'] for p in meta['aux']['planes'] if p['name'] == 'class')

def verify(d):
    meta = json.load(open(os.path.join(d, 'capture.json')))
    rows = load_index(d)
    w, h = meta['width'], meta['height']
    cls_bpp = class_bpp(meta)
    expect_aux = w * h * (8 + cls_bpp)
    bad = 0
    ticks = [int(r['tick']) for r in rows]
    for r in rows:
        pw, ph = png_size(os.path.join(d, r['color_file']))
        raw = read_aux_raw(os.path.join(d, r['aux_file']))
        if (pw, ph) != (w, h) or len(raw) != expect_aux:
            bad += 1; print('BAD', r['frame'], (pw, ph), len(raw))
    dt = sorted(set(b - a for a, b in zip(ticks, ticks[1:])))
    print(f"{len(rows)} frames, {w}x{h}, tick deltas {dt}, frames_written={meta.get('frames_written')} errors={meta.get('write_errors')}, bad={bad}")
    return bad == 0 and len(rows) == meta.get('frames_written') and len(dt) <= 1

def split(d, n=2):
    rows = load_index(d)
    print("input_a,target,input_b")
    for i in range(0, len(rows) - n, n):
        for k in range(1, n):
            print(f"{rows[i]['color_file']},{rows[i + k]['color_file']},{rows[i + n]['color_file']}")

def stats(d):
    import numpy as np
    from PIL import Image
    meta = json.load(open(os.path.join(d, 'capture.json'))); w, h = meta['width'], meta['height']
    rows = load_index(d)
    cls_hist = np.zeros(5); mv_mag = []; overlaps = []; births = 0; deaths = 0; px_total = 0
    cch = class_bpp(meta) // 2
    prev = None; prev2 = None; psnr_repeat = []; psnr_blend = []
    def psnr(a, b):
        mse = np.mean((a.astype(np.float64) - b.astype(np.float64)) ** 2)
        return 99.0 if mse == 0 else 10 * np.log10(255.0 ** 2 / mse)
    for i, r in enumerate(rows):
        raw = read_aux_raw(os.path.join(d, r['aux_file']))
        motion = np.frombuffer(raw[:w * h * 8], dtype=np.float16).reshape(h, w, 4)
        plane = np.frombuffer(raw[w * h * 8:], dtype=np.float16).reshape(h, w, cch)
        cls = plane[..., 0]; remaining = plane[..., 1] if cch > 1 else None
        c = np.rint(cls).astype(np.int32).clip(0, 4)
        cls_hist += np.bincount(c.ravel(), minlength=5)[:5]
        fg = c > 0
        mv_mag.append(float(np.mean(np.hypot(motion[..., 0][fg], motion[..., 1][fg]))) if fg.any() else 0.0)
        overlaps.append(float(motion[..., 3].max()))
        fdt = float(r['frame_dt_s'])
        if fdt > 0: births += int(np.count_nonzero((motion[..., 2] < fdt) & fg))
        if fdt > 0 and remaining is not None: deaths += int(np.count_nonzero((remaining > 0) & (remaining <= fdt) & fg))
        px_total += int(fg.sum())
        img = np.asarray(Image.open(os.path.join(d, r['color_file'])).convert('RGB'))
        if prev is not None: psnr_repeat.append(psnr(prev, img))
        if prev2 is not None: psnr_blend.append(psnr(prev, 0.5 * (prev2.astype(np.float64) + img)))
        prev2, prev = prev, img
    n = len(rows)
    print(f"frames: {n}  foreground px/frame: {px_total / n:.0f}  class share bg/part/proj/enemy/player: {(cls_hist / cls_hist.sum()).round(4).tolist()}")
    print(f"mean |mv| over foreground: {np.mean(mv_mag):.3f} px/frame  max overlap: {max(overlaps):.0f}  born-this-frame px/frame: {births / n:.0f}  gone-next-frame px/frame: {(deaths / n) if cch > 1 else float('nan'):.0f}")
    print(f"baseline PSNR (dB)  repeat-previous: mean {np.mean(psnr_repeat):.2f} min {np.min(psnr_repeat):.2f}   blend-neighbours: mean {np.mean(psnr_blend):.2f} min {np.min(psnr_blend):.2f}")

if __name__ == '__main__':
    if len(sys.argv) < 3: print(__doc__); sys.exit(2)
    cmd, d = sys.argv[1], sys.argv[2]
    if cmd == 'verify': sys.exit(0 if verify(d) else 1)
    elif cmd == 'split': split(d, int(sys.argv[3]) if len(sys.argv) > 3 else 2)
    elif cmd == 'stats': stats(d)
    else: print(__doc__); sys.exit(2)
