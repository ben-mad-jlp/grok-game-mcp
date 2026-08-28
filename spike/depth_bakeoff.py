"""Depth model bake-off: Depth Pro vs Depth Anything V2.

Runs both models on the same input image and saves:
  <stem>_depthpro_depth.png   — Depth Pro depth map (greyscale, 16-bit)
  <stem>_depthpro.glb         — relief mesh from Depth Pro
  <stem>_dav2_depth.png       — DAv2 depth map
  <stem>_dav2.glb             — relief mesh from DAv2
  <stem>_compare.png          — side-by-side: input | DP depth | DAv2 depth

Run on the box (depth_pro_env venv + transformers):
  source ~/Projects/ml/grok3d/depth_pro_env/bin/activate
  python3 ~/spike/depth_bakeoff.py <image.png> [--z-scale 0.3] [--max-side 512]
"""

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ap = argparse.ArgumentParser()
ap.add_argument("image", help="Input PNG/JPG")
ap.add_argument("--max-side", type=int, default=512)
ap.add_argument("--z-scale", type=float, default=0.3)
ap.add_argument("--out-dir", default=None, help="Output directory (default: same as image)")
args = ap.parse_args()

img_path = Path(args.image)
out_dir = Path(args.out_dir) if args.out_dir else img_path.parent
out_dir.mkdir(parents=True, exist_ok=True)
stem = img_path.stem

img_pil = Image.open(img_path).convert("RGB")
W, H = img_pil.size
scale = min(args.max_side / W, args.max_side / H, 1.0)
if scale < 1.0:
    W, H = int(W * scale), int(H * scale)
    img_pil = img_pil.resize((W, H), Image.LANCZOS)

print(f"Input: {img_path.name}  →  {W}×{H}")

# ── helpers ──────────────────────────────────────────────────────────────────

def save_depth_png(depth_norm: np.ndarray, path: Path):
    """Save normalised [0,1] float depth as 16-bit greyscale PNG."""
    arr16 = (depth_norm * 65535).clip(0, 65535).astype(np.uint16)
    Image.fromarray(arr16, mode="I;16").save(path)
    print(f"  depth map → {path}")


def depth_to_glb(depth_norm: np.ndarray, focal_px: float, img_pil_tex: Image.Image,
                 out_path: Path, z_scale: float = 0.3):
    """Back-project depth → quad relief mesh → GLB."""
    H2, W2 = depth_norm.shape
    cx, cy = W2 / 2.0, H2 / 2.0
    fx = fy = focal_px

    us, vs = np.meshgrid(np.arange(W2), np.arange(H2))
    xs = (us - cx) / fx * depth_norm
    ys = -((vs - cy) / fy * depth_norm)
    zs = depth_norm * z_scale

    verts = np.stack([xs, ys, zs], axis=-1).reshape(-1, 3)
    verts[:, 0] = (verts[:, 0] - verts[:, 0].mean()) / (W2 / 2.0) * 0.5
    verts[:, 1] = (verts[:, 1] - verts[:, 1].mean()) / (H2 / 2.0) * 0.5

    uvs_u = (us / (W2 - 1)).reshape(-1)
    uvs_v = (vs / (H2 - 1)).reshape(-1)

    rows, cols = H2 - 1, W2 - 1
    i0 = (np.arange(rows)[:, None] * W2 + np.arange(cols)).reshape(-1)
    i1, i2, i3 = i0 + 1, i0 + W2 + 1, i0 + W2
    faces = np.concatenate([
        np.stack([i0, i2, i1], axis=1),
        np.stack([i0, i3, i2], axis=1),
    ], axis=0)

    import trimesh, io
    from trimesh.visual.texture import TextureVisuals
    from trimesh.visual.material import PBRMaterial

    mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
    uv = np.stack([uvs_u, uvs_v], axis=-1)
    buf = io.BytesIO()
    img_pil_tex.save(buf, format="PNG")
    mat = PBRMaterial(
        baseColorTexture=Image.open(io.BytesIO(buf.getvalue())),
        metallicFactor=0.0,
        roughnessFactor=0.9,
    )
    mesh.visual = TextureVisuals(uv=uv, material=mat)
    mesh.export(str(out_path))
    print(f"  GLB → {out_path}")
    return mesh


# ── Depth Pro ─────────────────────────────────────────────────────────────────
dp_depth = None
dp_focal = None
print("\n── Depth Pro ──")
try:
    import depth_pro, torch
    model, transform = depth_pro.create_model_and_transforms()
    model.eval()
    inp = transform(img_pil)
    with torch.no_grad():
        pred = model.infer(inp)
    raw = pred["depth"].squeeze().cpu().numpy()
    dp_focal = float(pred["focallength_px"])
    print(f"  focal={dp_focal:.1f}px  depth {raw.min():.2f}–{raw.max():.2f}m")
    dp_depth = (raw - raw.min()) / (raw.max() - raw.min() + 1e-8)
    if dp_depth.shape != (H, W):
        dp_depth = np.asarray(
            Image.fromarray((dp_depth * 65535).astype(np.uint16)).resize((W, H), Image.BILINEAR),
            dtype=np.float32,
        ) / 65535.0
    save_depth_png(dp_depth, out_dir / f"{stem}_depthpro_depth.png")
    depth_to_glb(dp_depth, dp_focal, img_pil,
                 out_dir / f"{stem}_depthpro.glb", args.z_scale)
except ImportError:
    print("  depth_pro not installed — skipping")
except Exception as e:
    print(f"  Depth Pro error: {e}")

# ── Depth Anything V2 ─────────────────────────────────────────────────────────
dav2_depth = None
print("\n── Depth Anything V2 ──")
try:
    from transformers import pipeline as hf_pipeline
    pipe = hf_pipeline(
        "depth-estimation",
        model="depth-anything/Depth-Anything-V2-Small-hf",
    )
    result = pipe(img_pil)
    raw = np.asarray(result["depth"], dtype=np.float32)
    raw = (raw - raw.min()) / (raw.max() - raw.min() + 1e-8)
    dav2_depth = 1.0 - raw  # invert: DAv2 outputs inverse depth
    if dav2_depth.shape != (H, W):
        dav2_depth = np.asarray(
            Image.fromarray((dav2_depth * 65535).astype(np.uint16)).resize((W, H), Image.BILINEAR),
            dtype=np.float32,
        ) / 65535.0
    focal_est = W * (50.0 / 36.0)
    print(f"  focal est={focal_est:.1f}px (50mm equiv)")
    save_depth_png(dav2_depth, out_dir / f"{stem}_dav2_depth.png")
    depth_to_glb(dav2_depth, focal_est, img_pil,
                 out_dir / f"{stem}_dav2.glb", args.z_scale)
except ImportError:
    print("  transformers not installed — skipping")
except Exception as e:
    print(f"  DAv2 error: {e}")

# ── Side-by-side comparison PNG ───────────────────────────────────────────────
panels = [img_pil]
labels = ["input"]
for d, label in [(dp_depth, "Depth Pro"), (dav2_depth, "DAv2")]:
    if d is not None:
        grey = Image.fromarray((d * 255).clip(0, 255).astype(np.uint8)).convert("RGB")
        panels.append(grey)
        labels.append(label)

if len(panels) > 1:
    pw = W * len(panels)
    compare = Image.new("RGB", (pw, H), (30, 30, 30))
    for i, panel in enumerate(panels):
        compare.paste(panel, (i * W, 0))
    cmp_path = out_dir / f"{stem}_compare.png"
    compare.save(cmp_path)
    print(f"\nComparison saved: {cmp_path}")
    print(f"Labels (left→right): {' | '.join(labels)}")
else:
    print("\nNo depth maps produced — check model installs.")

print("\nDone. Open the GLBs in Blender (File → Import → glTF) to compare relief quality.")
