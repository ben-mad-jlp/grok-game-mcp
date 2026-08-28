#!/usr/bin/env bash
# Install deps for depth_relief.py on the box (CUDA-capable Linux).
# Run once: bash spike/box/ensure_depth_relief.sh
set -euo pipefail

PY=${PYTHON:-python3}
PIP="$PY -m pip"

echo "=== Checking / installing depth relief deps ==="

# Core numerical + mesh
$PIP install -q --upgrade pillow numpy trimesh

# Depth Anything V2 via HuggingFace (simplest, no build step)
$PIP install -q transformers accelerate

# Apple Depth Pro (metric depth + focal length estimation)
# Requires: Python >=3.9, torch, clone + pip install
if ! $PY -c "import depth_pro" 2>/dev/null; then
  echo "Installing Depth Pro from Apple ML Research …"
  REPO=/tmp/ml-depth-pro
  if [ ! -d "$REPO" ]; then
    git clone --depth 1 https://github.com/apple/ml-depth-pro.git "$REPO"
  fi
  $PIP install -q -e "$REPO"
  # Download checkpoint (~1.7 GB) if not present
  CKPT_DIR="$REPO/checkpoints"
  mkdir -p "$CKPT_DIR"
  if [ ! -f "$CKPT_DIR/depth_pro.pt" ]; then
    echo "Downloading Depth Pro checkpoint (~1.7 GB) …"
    # Official HuggingFace mirror
    $PY -c "
from huggingface_hub import hf_hub_download
path = hf_hub_download(
    repo_id='apple/DepthPro',
    filename='depth_pro.pt',
    local_dir='$CKPT_DIR',
)
print('checkpoint →', path)
"
  fi
  echo "Depth Pro ready."
else
  echo "depth_pro already installed."
fi

echo "=== All deps OK ==="
echo "Run: python3 spike/depth_relief.py <image.png>"
