#!/usr/bin/env bash
# SPIKE — COLMAP sparse SfM, CPU-only, masked, sequential (turntable video) matching.
set -e
W="$(cd "$(dirname "$0")" && pwd)/work"
DB="$W/db.db"
rm -f "$DB"; rm -rf "$W/sparse"; mkdir -p "$W/sparse"

echo "== feature_extractor (CPU SIFT, masked, single shared camera) =="
colmap feature_extractor \
  --database_path "$DB" \
  --image_path "$W/images" \
  --ImageReader.mask_path "$W/masks" \
  --ImageReader.single_camera 1 \
  --ImageReader.camera_model SIMPLE_RADIAL \
  --FeatureExtraction.use_gpu 0 \
  --SiftExtraction.estimate_affine_shape 1 \
  --SiftExtraction.domain_size_pooling 1

echo "== exhaustive_matcher (CPU; 48 imgs is cheap, robust) =="
colmap exhaustive_matcher \
  --database_path "$DB" \
  --FeatureMatching.use_gpu 0

echo "== mapper (incremental SfM) =="
colmap mapper \
  --database_path "$DB" \
  --image_path "$W/images" \
  --output_path "$W/sparse"

echo "== model summary =="
colmap model_analyzer --path "$W/sparse/0" 2>&1 || true
echo "registered images:"
ls "$W/sparse" 2>/dev/null && colmap model_converter --input_path "$W/sparse/0" --output_path "$W/sparse/0" --output_type TXT 2>/dev/null || true
grep -c "^[0-9]" "$W/sparse/0/images.txt" 2>/dev/null | awk '{print "(images.txt lines — divide by 2 for cameras)"}' || true
