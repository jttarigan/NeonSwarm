"""Reads NeonSwarm ground-truth captures (format_version 2) and serves interpolation triplets.

A capture directory holds F%05d.png (colour as presented), F%05d.aux (raw-deflate fp16 planes:
motion rgba16f = mv_x, mv_y [px per frame, +y down], age_s, overlap; class rg16f = object class,
remaining_s) and index.csv (tick, camera delta, frame dt). See docs/ARCHITECTURE.md in the repo.

A sample is three consecutive 60 Hz frames (t-1, t, t+1): the model sees t-1 and t+1 — what a 30 Hz
renderer would have produced — plus their engine-side planes, and must produce t.
"""
import csv, json, os, zlib
import numpy as np
import torch
from PIL import Image
from torch.utils.data import Dataset

PX_PER_UNIT = 36.0   # 720 px across a view 20 world units wide (portrait; same scale on both axes)


def find_captures(root, split):
    """Capture dirs of one split, from <root>/manifest.json (written by tools/make_dataset.py)."""
    man = json.load(open(os.path.join(root, "manifest.json")))
    return [os.path.join(root, c["path"], "capture") for c in man["captures"] if c["split"] == split and c["ok"]]


class Capture:
    def __init__(self, path):
        self.path = path
        self.meta = json.load(open(os.path.join(path, "capture.json")))
        assert self.meta["format_version"] >= 2, f"{path}: needs capture format_version 2 (remaining_s plane)"
        self.w, self.h = self.meta["width"], self.meta["height"]
        with open(os.path.join(path, "index.csv")) as f:
            self.rows = list(csv.DictReader(f))

    def __len__(self):
        return len(self.rows)

    def color(self, i):
        """uint8 [H,W,3]"""
        return np.asarray(Image.open(os.path.join(self.path, self.rows[i]["color_file"])).convert("RGB"))

    def aux(self, i):
        """float32 planes: motion [H,W,4] (mv_x, mv_y, age_s, overlap), cls [H,W,2] (class, remaining_s)."""
        with open(os.path.join(self.path, self.rows[i]["aux_file"]), "rb") as f:
            raw = zlib.decompress(f.read(), -15)
        n = self.w * self.h
        motion = np.frombuffer(raw, dtype=np.float16, count=n * 4).reshape(self.h, self.w, 4)
        cls = np.frombuffer(raw, dtype=np.float16, count=n * 2, offset=n * 8).reshape(self.h, self.w, 2)
        return motion.astype(np.float32), cls.astype(np.float32)

    def background_mv(self, i):
        """Image-space displacement (px, +y down) of the static background since the previous frame."""
        r = self.rows[i]
        return -float(r["camera_dx"]) * PX_PER_UNIT, float(r["camera_dy"]) * PX_PER_UNIT


def planes(cap, i, born_window=1.0):
    """Engine-side planes of frame i as a float32 [8,H,W] array (names in PLANE_NAMES).
    mv is filled in on the background from the camera delta (the aux plane only covers object cores).
    born_window: an object counts as "born" if it appeared within that many frame windows — the pilot used 1,
    but the model's OTHER input frame is two windows away, so 2 marks exactly the objects absent from it
    (the dying plane already uses the symmetric 2-window rule). youth/doom are continuous versions of the
    same two facts (1 = just spawned / about to die, 0 = background or long-lived) for `--aux-planes`."""
    motion, cls = cap.aux(i)
    k = np.rint(cls[..., 0])
    fg = k > 0
    bx, by = cap.background_mv(i)
    mvx = np.where(fg, motion[..., 0], bx)
    mvy = np.where(fg, motion[..., 1], by)
    dt = float(cap.rows[i]["frame_dt_s"])
    age, rem = motion[..., 2], cls[..., 1]
    born = (fg & (age < born_window * dt)).astype(np.float32)                    # appeared within the window
    dying = (fg & (rem > 0) & (rem <= 2 * dt)).astype(np.float32)                # gone within the next 30 Hz window
    particle = (k == 1).astype(np.float32)
    solid = (k >= 2).astype(np.float32)                                         # projectile / enemy / player
    youth = np.where(fg, 1 - np.clip(age / LIFE_S, 0, 1), 0).astype(np.float32)
    doom = np.where(fg & (rem >= 0), 1 - np.clip(rem / LIFE_S, 0, 1), 0).astype(np.float32)   # rem<0 = unknown → 0
    return np.stack([mvx, mvy, born, dying, particle, solid, youth, doom]).astype(np.float32)

PLANE_NAMES = ["mv_x", "mv_y", "born", "dying", "particle", "solid", "youth", "doom"]
LIFE_S = 3.0   # particle lifetime ceiling (0–2.99 s in the captures); scales the youth/doom planes


class Triplets(Dataset):
    """(t-1, t, t+1) triplets over a list of captures; `crop` > 0 → `crops_per_item` random crops, else full frames."""

    def __init__(self, capture_dirs, crop=256, crops_per_item=4, stride=1, seed=0, born_window=1.0):
        self.caps = [Capture(p) for p in capture_dirs]
        self.born_window = born_window
        self.items = [(c, i) for c, cap in enumerate(self.caps) for i in range(1, len(cap) - 1, stride)]
        self.crop, self.crops_per_item, self.seed = crop, crops_per_item, seed

    def __len__(self):
        return len(self.items)

    def __getitem__(self, n):
        c, i = self.items[n]
        cap = self.caps[c]
        f0, ft, f1 = (np.transpose(cap.color(j), (2, 0, 1)) for j in (i - 1, i, i + 1))
        p0, p1 = planes(cap, i - 1, self.born_window), planes(cap, i + 1, self.born_window)
        motion_t, cls_t = cap.aux(i)
        kt = np.rint(cls_t[..., 0])
        dt = float(cap.rows[i]["frame_dt_s"])
        # Ground-truth regions of the TARGET frame, for loss weighting and masked metrics only (never a model input).
        region = np.stack([(kt == 1), (kt >= 2), (kt > 0) & (motion_t[..., 2] < dt),
                           (kt > 0) & (cls_t[..., 1] > 0) & (cls_t[..., 1] <= dt)]).astype(np.float32)
        out = {"f0": f0, "ft": ft, "f1": f1, "p0": p0, "p1": p1, "region": region}
        if self.crop > 0:
            rng = np.random.default_rng((self.seed, n, torch.initial_seed() % (2 ** 31)))
            h, w = ft.shape[1:]
            crops = []
            for _ in range(self.crops_per_item):
                y, x = int(rng.integers(0, h - self.crop + 1)), int(rng.integers(0, w - self.crop + 1))
                crops.append({k: v[:, y:y + self.crop, x:x + self.crop] for k, v in out.items()})
            out = {k: np.stack([c[k] for c in crops]) for k in out}
        return {k: torch.from_numpy(np.ascontiguousarray(v)) for k, v in out.items()}

REGION_NAMES = ["particle", "solid", "born", "dying"]


def collate_crops(batch):
    """Items already hold [crops, C, h, w]; concatenate them into one batch."""
    return {k: torch.cat([b[k] for b in batch]) for k in batch[0]}
