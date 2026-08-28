#!/usr/bin/env bash
# Depth Pro vs Depth Anything V2 bake-off -> single-image relief meshes.
# Run on the box (192.168.1.123). Usage: bash depth_bakeoff.sh <image-basename-in-grok3d>
# e.g. bash depth_bakeoff.sh rock-seed.png
set -e
cd ~/Projects/ml/grok3d
IMG="${1:-rock-seed.png}"
PY=~/Projects/ml/grok3d/4D-Humans/.venv/bin/python      # has torch 2.4 cu121
BPY=~/Projects/ml/grok3d/UniRig/.venv/bin/python        # has bpy 4.2

# --- one-time installs (safe to re-run; comment out once done) -------------------------
# Depth Anything V2 is just transformers; Depth Pro is Apple's package + a checkpoint dl.
$PY -c "import transformers" 2>/dev/null || $PY -m pip install -q transformers
$PY -c "import depth_pro"   2>/dev/null || $PY -m pip install -q "git+https://github.com/apple/ml-depth-pro.git"
# Depth Pro checkpoint (first run downloads to ./checkpoints if the package doesn't auto-fetch):
#   mkdir -p checkpoints && wget -P checkpoints https://ml-site.cdn-apple.com/models/depth-pro/depth_pro.pt

base="${IMG%.*}"
for M in depthpro depthanything; do
  OUT="depth_out/${base}_${M}"
  echo "=== $M on $IMG ==="
  $PY 4D-Humans/depth_infer.py "$M" "$IMG" "$OUT"
  $BPY UniRig/depth_to_relief.py "$OUT/depth.npy" "$OUT/meta.json" "$IMG" "$OUT/relief.glb" 4 1.0
done
echo "DONE -> depth_out/${base}_depthpro/relief.glb  and  ${base}_depthanything/relief.glb"
