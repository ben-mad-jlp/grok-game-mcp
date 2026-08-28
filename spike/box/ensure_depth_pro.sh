#!/usr/bin/env bash
# Install Depth Pro + server deps into a dedicated venv on the GPU box.
# Run once: bash ensure_depth_pro.sh
set -euo pipefail

ROOT=~/Projects/ml/grok3d
VENV=$ROOT/depth_pro_env

mkdir -p "$ROOT"
if [ ! -d "$VENV" ]; then
  python3 -m venv "$VENV"
fi

source "$VENV/bin/activate"
pip install --upgrade pip

# Apple Depth Pro (model weights download on first model.infer() call via huggingface_hub)
pip install "git+https://github.com/apple/ml-depth-pro"

# Server + mesh deps
pip install trimesh pillow numpy fastapi uvicorn python-multipart

echo ""
echo "Done. Start the server with:"
echo "  source $VENV/bin/activate && python $(dirname "$0")/depth_relief_server.py --port 8079"
