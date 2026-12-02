"""Whole-frame and region-masked PSNR. Whole-frame PSNR hides particle errors (particles are < 5 % of the
pixels), so every number is also reported on the target frame's ground-truth regions."""
import torch


def psnr_sums(pred, target, region):
    """Squared-error sums and pixel counts: whole frame + each region plane. pred/target 0..1 [B,3,H,W], region [B,R,H,W]."""
    se = ((pred - target) ** 2).mean(1, keepdim=True)            # [B,1,H,W]
    sums = [se.sum().item()] + (se * region).sum((0, 2, 3)).tolist()
    counts = [float(se.numel())] + region.sum((0, 2, 3)).tolist()
    return torch.tensor(sums, dtype=torch.float64), torch.tensor(counts, dtype=torch.float64)


def to_psnr(sums, counts):
    mse = sums / counts.clamp(min=1)
    return (10 * torch.log10(1.0 / mse.clamp(min=1e-12))).tolist()
