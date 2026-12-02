"""Post-install check: which device PyTorch sees, whether the dataset is in place, and a 10-second speed test."""
import os, time
import torch
from .model import FusionNet
from .train import pick_device


def main():
    dev = pick_device()
    print(f"PyTorch {torch.__version__}, device: {dev}" + (f" — {torch.cuda.get_device_name(0)}, {torch.cuda.get_device_properties(0).total_memory / 2**30:.1f} GB" if dev.type == "cuda" else ""))
    if dev.type != "cuda":
        print("  NOTE: no CUDA GPU visible. On the PC this means the NVIDIA driver is too old for this PyTorch build:\n"
              "  update the driver (nvidia.com/drivers), or re-run setup with  set TORCH_CUDA=cu118  first.")
    man = os.path.join("data", "pilot-v0", "manifest.json")
    print("dataset:", "found " + man if os.path.exists(man) else "MISSING — copy the pilot-v0 folder to training/data/pilot-v0")
    model = FusionNet().to(dev); opt = torch.optim.AdamW(model.parameters())
    f = lambda c: torch.rand(16, c, 256, 256, device=dev)
    n, t0 = 0, time.time()
    while time.time() - t0 < 10:
        with torch.autocast("cuda", dtype=torch.float16, enabled=dev.type == "cuda"):
            loss = (model(f(3), f(3), f(8), f(8)) - f(3)).abs().mean()
        opt.zero_grad(); loss.backward(); opt.step(); n += 16
        if dev.type == "cuda": torch.cuda.synchronize()
    rate = n / (time.time() - t0)
    print(f"speed: {rate:.0f} crops/s (GPU only) → the default 40000-iteration run is at least {40000 * 16 / rate / 3600:.1f} h")


if __name__ == "__main__":
    main()
