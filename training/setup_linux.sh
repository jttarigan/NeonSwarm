#!/bin/bash
# One-time setup on Linux (NVIDIA driver required) or macOS (uses MPS/CPU). No sudo.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$PATH"
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
uv venv --python 3.12 --allow-existing .venv
if [ "$(uname)" = Darwin ]; then uv pip install --python .venv/bin/python torch
else uv pip install --python .venv/bin/python torch --index-url "https://download.pytorch.org/whl/${TORCH_CUDA:-cu126}"; fi
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m nsfg.check
echo "Setup finished. Next: ./train.sh"
