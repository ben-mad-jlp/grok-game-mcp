"""Auto-rig HTTP service for grok-game-mcp (runs in the UniRig venv on trimaxion).
POST /rig  (multipart: `mesh` GLB; form: faces_target, fmt=glb|fbx)
  → UniRig neural skeleton + Blender bone-heat weights → rigged GLB/FBX binary.
GET  /health
Run: cd ~/Projects/ml/grok3d/UniRig && \
  CUDA_HOME=/usr/local/cuda PATH=/usr/local/cuda/bin:$PATH PYOPENGL_PLATFORM=egl \
  .venv/bin/python -m uvicorn rig_server:app --host 0.0.0.0 --port 8078
"""
import os, tempfile, subprocess
from pathlib import Path
from fastapi import FastAPI, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse

ROOT = Path(os.path.expanduser("~/Projects/ml/grok3d/UniRig"))
PY = str(ROOT / ".venv" / "bin" / "python")
app = FastAPI(title="grok3d-rig")


def env():
    e = os.environ.copy()
    e["PATH"] = f"{ROOT}/.venv/bin:/usr/local/cuda/bin:" + e.get("PATH", "")
    e["CUDA_HOME"] = "/usr/local/cuda"
    e["PYOPENGL_PLATFORM"] = "egl"          # headless GL for the skeleton extract
    return e


@app.get("/health")
def health():
    return {"status": "ok", "service": "rig", "method": "UniRig skeleton + Blender bone-heat"}


@app.post("/rig")
async def rig(mesh: UploadFile = File(...), faces_target: int = Form(8000), fmt: str = Form("glb")):
    (ROOT / "tmp_jobs").mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="rig_", dir=str(ROOT / "tmp_jobs")))
    in_mesh = work / "input.glb"
    in_mesh.write_bytes(await mesh.read())
    skel = work / "skeleton.fbx"
    out_glb = work / "rigged.glb"
    out_fbx = work / "rigged.fbx"
    try:
        # 1. UniRig neural skeleton
        subprocess.run(
            ["bash", "launch/inference/generate_skeleton.sh", "--input", str(in_mesh),
             "--output", str(skel), "--faces_target_count", str(faces_target), "--force_override", "true"],
            cwd=str(ROOT), env=env(), check=True, timeout=600,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        # 2. Blender bone-heat weights + export (writes rigged.glb AND rigged.fbx).
        # NOTE: bpy-as-a-module often exits non-zero at interpreter shutdown even on success,
        # so DON'T trust the exit code here — verify the output files exist instead.
        r2 = subprocess.run(
            [PY, "rig_autoweight.py", str(in_mesh), str(skel), str(out_glb)],
            cwd=str(ROOT), env=env(), check=False, timeout=600,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if not out_glb.exists():
            return JSONResponse({"error": "rig (weights) failed", "stage_stderr": (r2.stderr or b"").decode()[-1500:]},
                                status_code=500)
    except subprocess.CalledProcessError as ex:
        return JSONResponse({"error": "rig (skeleton) failed", "stage_stderr": (ex.stderr or b"").decode()[-1500:]},
                            status_code=500)
    ret = out_glb if fmt == "glb" else out_fbx
    if not ret.exists():
        return JSONResponse({"error": f"no {fmt} produced"}, status_code=500)
    return FileResponse(str(ret), media_type="model/gltf-binary" if fmt == "glb" else "application/octet-stream",
                        filename=f"rigged.{fmt}")
