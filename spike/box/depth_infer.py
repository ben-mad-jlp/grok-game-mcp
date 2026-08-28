"""Image -> monocular depth, for the Depth Pro vs Depth Anything V2 bake-off.
Saves a float depth map (.npy), a viewable normalized PNG, and a meta.json (focal length,
size, model). Run on the box.

Depth Pro (metric + focal length):
  pip install git+https://github.com/apple/ml-depth-pro.git   (downloads checkpoint on first run)
  python depth_infer.py depthpro <image> <outdir>

Depth Anything V2 (relative depth, easy install via transformers):
  pip install transformers  (uses HF pipeline, downloads weights on first run)
  python depth_infer.py depthanything <image> <outdir>
"""
import sys, os, json
import numpy as np
from PIL import Image

MODEL, IMG, OUTDIR = sys.argv[1], sys.argv[2], sys.argv[3]
DEVICE = os.environ.get("DEPTH_DEVICE", "cuda")  # set DEPTH_DEVICE=cpu when GPU is busy (TRELLIS/RIG)
os.makedirs(OUTDIR, exist_ok=True)
W = H = None
focal_px = None

if MODEL == "depthpro":
    import torch, depth_pro
    model, transform = depth_pro.create_model_and_transforms()
    model = model.to(DEVICE).eval()
    image, _, f_px = depth_pro.load_rgb(IMG)
    W, H = image.shape[1], image.shape[0]
    with torch.no_grad():
        pred = model.infer(transform(image).to(DEVICE), f_px=f_px)
    depth = pred["depth"].squeeze().cpu().numpy()          # metric depth (meters), HxW
    focal_px = float(pred["focallength_px"].item()) if pred.get("focallength_px") is not None else (float(f_px) if f_px else None)

elif MODEL == "depthanything":
    import torch
    from transformers import pipeline
    pipe = pipeline("depth-estimation", model="depth-anything/Depth-Anything-V2-Large-hf",
                    device=0 if (DEVICE == "cuda" and torch.cuda.is_available()) else -1)
    pil = Image.open(IMG).convert("RGB")
    W, H = pil.size
    out = pipe(pil)
    depth = np.array(out["depth"], dtype=np.float32)       # relative (larger = nearer, model-dependent)
    # Depth Anything outputs inverse-depth-ish (near=bright). Normalize to a positive depth: invert.
    d = depth.astype(np.float32)
    d = (d - d.min()) / (d.max() - d.min() + 1e-8)
    depth = (1.0 - d) + 0.1                                # near small, far large; arbitrary scale
    focal_px = 0.7 * max(W, H)                             # GUESS (no metric info) — tune in relief step
else:
    raise SystemExit(f"unknown model {MODEL}")

np.save(os.path.join(OUTDIR, "depth.npy"), depth.astype(np.float32))
# viewable PNG (near = bright)
vis = depth.astype(np.float32)
vis = (vis - vis.min()) / (vis.max() - vis.min() + 1e-8)
Image.fromarray((255 * (1.0 - vis)).astype(np.uint8)).save(os.path.join(OUTDIR, "depth_vis.png"))
json.dump({"model": MODEL, "width": W, "height": H, "focal_px": focal_px,
           "depth_min": float(depth.min()), "depth_max": float(depth.max())},
          open(os.path.join(OUTDIR, "meta.json"), "w"), indent=2)
print(f"DEPTH {MODEL} -> {OUTDIR}  size={W}x{H} focal_px={focal_px} "
      f"depth=[{depth.min():.3f},{depth.max():.3f}]")
