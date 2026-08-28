"""depth-relief service for grok-game-mcp (runs on the GPU box).

POST /relief  (multipart: `image` PNG/JPG; form: grid_step=4, z_scale=1.0, texture_size=1024)
  → Depth Pro → metric depth + focal length → back-project → displacement grid → GLB with texture.
GET  /health

Pipeline:
  1. Depth Pro (Apple) estimates depth + focal length from one image (no calibration needed).
  2. Back-project each pixel: X=(u-cx)*D/f, Y=(v-cy)*D/f, Z=D.
  3. Subsample with grid_step → a manageable triangle mesh (two tris per cell).
  4. Project the source image as a UV texture (u/W, v/H).
  5. Pack into GLB via trimesh.

Install (once, on the box):
  cd ~/Projects/ml/grok3d
  python -m venv depth_pro_env
  source depth_pro_env/bin/activate
  pip install git+https://github.com/apple/ml-depth-pro trimesh pillow numpy fastapi uvicorn python-multipart

Run:
  source ~/Projects/ml/grok3d/depth_pro_env/bin/activate
  python depth_relief_server.py [--port 8079]
"""

import argparse
import io
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image
import trimesh
import uvicorn
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse

app = FastAPI(title="grok3d-depth-relief")

# --------------------------------------------------------------------------- #
#  Lazy-load Depth Pro (heavy model; load once on first request)               #
# --------------------------------------------------------------------------- #
_model = None
_transform = None

def _load_model():
    global _model, _transform
    if _model is None:
        import depth_pro
        _model, _transform = depth_pro.create_model_and_transforms(device="cuda")
        _model.eval()
    return _model, _transform


# --------------------------------------------------------------------------- #
#  Core: image → depth map + intrinsics                                        #
# --------------------------------------------------------------------------- #
def run_depth_pro(img_pil: Image.Image):
    """Return (depth_np [H,W] in metres, focal_px float, H int, W int)."""
    import torch
    model, transform = _load_model()
    rgb = img_pil.convert("RGB")
    W, H = rgb.size
    x = transform(rgb).unsqueeze(0).to("cuda")
    with torch.no_grad():
        out = model.infer(x)
    depth = out["depth"].squeeze().cpu().numpy()          # [H, W], metric metres
    fov_h = float(out.get("focallength_px", torch.tensor(W)).cpu())  # focal px
    return depth, fov_h, H, W


# --------------------------------------------------------------------------- #
#  Build relief mesh                                                            #
# --------------------------------------------------------------------------- #
def run_depth_anything_v2(img_pil: Image.Image):
    """Return (depth_np [H,W] normalised 0-1, focal_px estimate, H, W)."""
    from transformers import pipeline as hf_pipeline
    W, H = img_pil.size
    pipe = hf_pipeline(
        "depth-estimation",
        model="depth-anything/Depth-Anything-V2-Small-hf",
        device=0,  # GPU
    )
    result = pipe(img_pil.convert("RGB"))
    d = np.asarray(result["depth"], dtype=np.float32)
    d = (d - d.min()) / (d.max() - d.min() + 1e-8)
    d = 1.0 - d  # inverse depth → near=high
    # scale to plausible metric range (0-10 m) so z_scale behaves similarly to DepthPro
    d = d * 10.0
    focal_px = W * (50.0 / 36.0)  # 50 mm equiv on 36 mm sensor
    return d, focal_px, H, W


def depth_to_relief_glb(
    img_pil: Image.Image,
    grid_step: int = 4,
    z_scale: float = 1.0,
    texture_size: int = 1024,
    depth_model: str = "depthpro",
) -> bytes:
    if depth_model == "dav2":
        depth, focal_px, H, W = run_depth_anything_v2(img_pil)
    else:
        depth, focal_px, H, W = run_depth_pro(img_pil)

    # Subsample grid indices
    rows = np.arange(0, H, grid_step)
    cols = np.arange(0, W, grid_step)
    GH, GW = len(rows), len(cols)

    # Back-project: X=(u-cx)*D/f, Y=(v-cy)*D/f, Z=D  (Y flipped for right-hand up)
    cx, cy = W / 2.0, H / 2.0
    uu, vv = np.meshgrid(cols, rows)          # [GH, GW]
    D = depth[vv, uu]                          # [GH, GW]
    X = (uu - cx) * D / focal_px
    Y = -(vv - cy) * D / focal_px             # flip V → +Y up
    Z = D * z_scale

    vertices = np.stack([X, Y, Z], axis=-1).reshape(-1, 3)  # [GH*GW, 3]

    # UV coords (0-1, top-left origin)
    uv = np.stack([uu / W, vv / H], axis=-1).reshape(-1, 2)

    # Build faces: two tris per cell
    def idx(r, c):
        return r * GW + c

    faces = []
    for r in range(GH - 1):
        for c in range(GW - 1):
            a, b, c_, d = idx(r, c), idx(r, c + 1), idx(r + 1, c), idx(r + 1, c + 1)
            faces.append([a, b, c_])
            faces.append([b, d, c_])
    faces = np.array(faces, dtype=np.int32)

    # Texture: resize source image to texture_size
    tex_img = img_pil.convert("RGB").resize((texture_size, texture_size), Image.LANCZOS)
    tex_buf = io.BytesIO()
    tex_img.save(tex_buf, format="PNG")
    tex_bytes = tex_buf.getvalue()

    material = trimesh.visual.texture.SimpleMaterial(
        image=tex_img,
        diffuse=[255, 255, 255, 255],
    )
    tex_vis = trimesh.visual.TextureVisuals(
        uv=uv,
        material=material,
    )
    mesh = trimesh.Trimesh(
        vertices=vertices,
        faces=faces,
        visual=tex_vis,
        process=False,
    )

    with tempfile.NamedTemporaryFile(suffix=".glb", delete=False) as f:
        tmp = Path(f.name)
    mesh.export(str(tmp))
    data = tmp.read_bytes()
    tmp.unlink(missing_ok=True)
    return data


# --------------------------------------------------------------------------- #
#  FastAPI routes                                                               #
# --------------------------------------------------------------------------- #
@app.get("/health")
def health():
    try:
        _load_model()
        model_status = "loaded"
    except Exception as e:
        model_status = f"not loaded: {e}"
    return {
        "status": "ok",
        "service": "depth-relief",
        "method": "DepthPro → back-project → displacement mesh → GLB",
        "model": model_status,
    }


@app.post("/relief")
async def relief(
    image: UploadFile = File(...),
    grid_step: int = Form(4),
    z_scale: float = Form(1.0),
    texture_size: int = Form(1024),
    depth_model: str = Form("depthpro"),
):
    raw = await image.read()
    img_pil = Image.open(io.BytesIO(raw))
    glb = depth_to_relief_glb(img_pil, grid_step=grid_step, z_scale=z_scale, texture_size=texture_size, depth_model=depth_model)
    with tempfile.NamedTemporaryFile(suffix=".glb", delete=False) as f:
        tmp = Path(f.name)
        tmp.write_bytes(glb)
    return FileResponse(str(tmp), media_type="model/gltf-binary", filename="relief.glb")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8079)
    args = parser.parse_args()
    uvicorn.run(app, host="0.0.0.0", port=args.port)
