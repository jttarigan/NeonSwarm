# FusionCore input contract (pilot)

x: [1, 20, H, W] float, channels in order (the Core ML model takes it space-to-depth, CRD, as [1, 320, H/4, W/4] float16):

- `0..2` **f0** (3): rendered frame t-1, RGB 0..1 (as presented)
- `3..5` **f1** (3): rendered frame t+1
- `6..8` **w0** (3): f0 warped to t with -mv0 (backward warp, border clamp)
- `9..11` **w1** (3): f1 warped to t with +mv1
- `12..15` **m0** (4): planes ['born', 'dying', 'particle', 'solid'] of frame t-1, warped like f0
- `16..19` **m1** (4): planes ['born', 'dying', 'particle', 'solid'] of frame t+1, warped like f1

y: [1, 4, H, W]: `0` blend-mask logit (sigmoid → weight of w0, 1-weight of w1), `1..3` RGB residual (Core ML: [1, 64, H/4, W/4] before depth-to-space).
Output frame = clamp(mask*w0 + (1-mask)*w1 + residual, 0, 1) — done in the present shader, not on the NPU.
Trained flags: {"no_mv": false, "no_masks": false}
Plane rules, motion-vector units and warp convention: `contract` in fusion_core.json.
