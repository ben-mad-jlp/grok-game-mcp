"""TRELLIS image-to-3D HTTP service (resident model in VRAM) for grok-game-mcp.
POST /generate  (multipart: one or more `images`, form: seed, simplify, texture_size)
  -> returns the GLB binary.
GET  /health    -> {status, model, cuda}
Run on trimaxion:
  cd ~/Projects/ml/grok3d/TRELLIS && \
  CUDA_HOME=/usr/local/cuda PATH=/usr/local/cuda/bin:$PATH \
  .venv/bin/python -m uvicorn trellis_server:app --host 0.0.0.0 --port 8077
"""
import os, io, tempfile
os.environ.setdefault('ATTN_BACKEND', 'xformers')
os.environ.setdefault('SPCONV_ALGO', 'native')
import torch
from PIL import Image
from fastapi import FastAPI, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse
from trellis.pipelines import TrellisImageTo3DPipeline
from trellis.utils import postprocessing_utils

MODEL = "microsoft/TRELLIS-image-large"
app = FastAPI(title="grok3d-trellis")
_pipe = None

def pipe():
    # Load once into CPU RAM; move to GPU only while actively generating, then back to CPU.
    # This shares the 16GB card with the rig service (UniRig) — only one model on GPU at a time.
    global _pipe
    if _pipe is None:
        _pipe = TrellisImageTo3DPipeline.from_pretrained(MODEL)
    return _pipe

@app.on_event("startup")
def _warm():
    pipe()  # load weights into CPU RAM at startup (not GPU)

@app.get("/health")
def health():
    return {"status": "ok", "model": MODEL, "cuda": torch.cuda.is_available(),
            "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
            "loaded": _pipe is not None}

@app.post("/generate")
async def generate(images: list[UploadFile] = File(...), seed: int = Form(1),
                   simplify: float = Form(0.95), texture_size: int = Form(1024)):
    imgs = [Image.open(io.BytesIO(await f.read())).convert("RGBA") for f in images]
    p = pipe()
    try:
        p.cuda()  # bring weights onto the GPU for this request
        if len(imgs) == 1:
            outputs = p.run(imgs[0], seed=seed)
        else:
            outputs = p.run_multi_image(
                imgs, seed=seed,
                sparse_structure_sampler_params={"steps": 12, "cfg_strength": 7.5},
                slat_sampler_params={"steps": 12, "cfg_strength": 3})
        glb = postprocessing_utils.to_glb(outputs['gaussian'][0], outputs['mesh'][0],
                                          simplify=simplify, texture_size=texture_size)
    finally:
        p.cpu()                       # release VRAM so the rig service can use the GPU
        torch.cuda.empty_cache()
    out = tempfile.NamedTemporaryFile(suffix=".glb", delete=False)
    glb.export(out.name)
    return FileResponse(out.name, media_type="model/gltf-binary", filename="model.glb")
