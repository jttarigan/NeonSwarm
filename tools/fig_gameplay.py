"""Fig. 2: four captured game frames, one per load preset (the author, 12-02). Source: the pilot-v0 captures (iOS app in
the Simulator, 720 x 1280). Frame rule: of every tenth captured frame, the one with the most pixels above grey level 40.
Labels give the preset's alive cap, which the frame log shows was reached (100 / 250 / 500 / 250 enemies alive).
Frames are placed 1:1 (no resampling), no retouching. Run from the repo root: training/.venv/bin/python tools/fig_gameplay.py"""
import os
from PIL import Image, ImageDraw, ImageFont
D = "datasets/pilot-v0"
P = [("a", "train/CAP-S1P1-FAST-s101-w45", 280, "S1P1: 100 enemies"),
     ("b", "test/CAP-S2P2-EXTREME-s12345-w45", 150, "S2P2: 250 enemies"),
     ("c", "test/CAP-S3P3-MEDIUM-s12345-w5", 290, "S3P3: 500 enemies"),
     ("d", "train/CAP-S2P4-EXTREME-s101-w5", 260, "S2P4: 250 enemies")]
G, LAB, W, H, DPI = 36, 76, 720, 1280, 576     # 2 x 2, one column: panels 1.25 in wide (12-02, the author)
im = Image.new("RGB", (2 * W + G, 2 * (H + LAB)), "white")
dr = ImageDraw.Draw(im)
font = ImageFont.truetype("/System/Library/Fonts/HelveticaNeue.ttc", 54)   # 6.8 pt
for i, (t, d, f, lab) in enumerate(P):
    x, y = (i % 2) * (W + G), (i // 2) * (H + LAB)
    im.paste(Image.open(f"{D}/{d}/capture/F{f:05d}.png").convert("RGB"), (x, y))
    dr.text((x + W / 2, y + H + LAB / 2), f"({t}) {lab}", fill="black", font=font, anchor="mm")
os.makedirs("docs/figures", exist_ok=True)
im.save("docs/figures/fig2-gameplay.png", dpi=(DPI, DPI))
im.save("docs/figures/fig2-gameplay.pdf", resolution=DPI, quality=97, subsampling=0)
print(im.size)
