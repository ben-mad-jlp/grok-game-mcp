"""CPU z-buffer textured turntable renderer (real occlusion + bilinear texture + Lambert).
Renders work/v2_textured.glb properly. Run: spike/.venv/bin/python spike/render_turntable.py
"""
import numpy as np, os, sys
from pathlib import Path
from PIL import Image
import trimesh, pycolmap

W = Path(__file__).parent / "work"
RES = 480
GLB = sys.argv[1] if len(sys.argv) > 1 else str(W / "v2_textured.glb")
UPMODE = sys.argv[2] if len(sys.argv) > 2 else "colmap"  # 'colmap' | 'z'
mesh = trimesh.load(GLB, force="mesh", process=False)
V = np.asarray(mesh.vertices, np.float64)
F = np.asarray(mesh.faces, np.int64)
UV = np.asarray(mesh.visual.uv, np.float64)
tex = np.asarray(mesh.visual.material.baseColorTexture.convert("RGB"), np.float32)
TH, TW = tex.shape[:2]
FN = np.asarray(mesh.face_normals, np.float64)

# object up axis
if UPMODE == "z":
    up = np.array([0, 0, 1.0])           # canonical-frame mesh (multi-orbit)
else:
    rec = pycolmap.Reconstruction(str(W / "sparse" / "0"))
    Cs = np.array([(-(im.cam_from_world().matrix()[:, :3].T) @ im.cam_from_world().matrix()[:, 3])
                   for im in rec.images.values()])
    _, _, Vt = np.linalg.svd(Cs - Cs.mean(0)); up = Vt[2]
    if np.dot(V.mean(0) - Cs.mean(0), up) < 0: up = -up
    up /= np.linalg.norm(up)

center = (V.max(0) + V.min(0)) / 2
radius = np.linalg.norm(V.max(0) - V.min(0)) * 0.9
e1 = np.cross(up, [1, 0, 0]);
if np.linalg.norm(e1) < 1e-6: e1 = np.cross(up, [0, 1, 0])
e1 /= np.linalg.norm(e1); e2 = np.cross(up, e1)
focal = RES * 1.1

def sample(uv):  # bilinear, uv in [0,1], v flipped for image rows
    u = np.clip(uv[:, 0], 0, 1) * (TW - 1); v = (1 - np.clip(uv[:, 1], 0, 1)) * (TH - 1)
    x0 = np.floor(u).astype(int); y0 = np.floor(v).astype(int)
    x1 = np.minimum(x0 + 1, TW - 1); y1 = np.minimum(y0 + 1, TH - 1)
    fx = (u - x0)[:, None]; fy = (v - y0)[:, None]
    return (tex[y0, x0] * (1 - fx) * (1 - fy) + tex[y0, x1] * fx * (1 - fy)
            + tex[y1, x0] * (1 - fx) * fy + tex[y1, x1] * fx * fy)

def render(az):
    cp = center + radius * (np.cos(az) * e1 + np.sin(az) * e2) + up * radius * 0.33
    fwd = center - cp; fwd /= np.linalg.norm(fwd)
    right = np.cross(fwd, up); right /= np.linalg.norm(right)
    camup = np.cross(right, fwd)
    rel = V - cp
    x = rel @ right; y = rel @ camup; z = rel @ fwd
    sx = focal * x / z + RES / 2; sy = RES / 2 - focal * y / z
    S = np.stack([sx, sy], 1)
    L = -fwd  # headlight
    img = np.full((RES, RES, 3), 244, np.float32)
    zb = np.full((RES, RES), 1e9)
    order = np.argsort(-z[F].mean(1))  # far first (helps but z-buffer is authoritative)
    for fi in order:
        a, b, c = F[fi]
        if z[a] <= 0 or z[b] <= 0 or z[c] <= 0: continue
        pa, pb, pc = S[a], S[b], S[c]
        minx = max(int(np.floor(min(pa[0], pb[0], pc[0]))), 0)
        maxx = min(int(np.ceil(max(pa[0], pb[0], pc[0]))), RES - 1)
        miny = max(int(np.floor(min(pa[1], pb[1], pc[1]))), 0)
        maxy = min(int(np.ceil(max(pa[1], pb[1], pc[1]))), RES - 1)
        if maxx < minx or maxy < miny: continue
        xs, ys = np.meshgrid(np.arange(minx, maxx + 1), np.arange(miny, maxy + 1))
        px = xs.ravel() + 0.5; py = ys.ravel() + 0.5
        d = (pb[1] - pc[1]) * (pa[0] - pc[0]) + (pc[0] - pb[0]) * (pa[1] - pc[1])
        if abs(d) < 1e-9: continue
        w0 = ((pb[1] - pc[1]) * (px - pc[0]) + (pc[0] - pb[0]) * (py - pc[1])) / d
        w1 = ((pc[1] - pa[1]) * (px - pc[0]) + (pa[0] - pc[0]) * (py - pc[1])) / d
        w2 = 1 - w0 - w1
        inside = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        if not inside.any(): continue
        w0, w1, w2 = w0[inside], w1[inside], w2[inside]
        xi = xs.ravel()[inside]; yi = ys.ravel()[inside]
        zz = w0 * z[a] + w1 * z[b] + w2 * z[c]
        cur = zb[yi, xi]; better = zz < cur
        if not better.any(): continue
        xi, yi, w0, w1, w2, zz = xi[better], yi[better], w0[better], w1[better], w2[better], zz[better]
        uv = w0[:, None] * UV[a] + w1[:, None] * UV[b] + w2[:, None] * UV[c]
        col = sample(uv) * 1.18  # mild exposure lift
        shade = 0.60 + 0.55 * max(0.0, FN[fi] @ L)
        img[yi, xi] = np.clip(col * shade, 0, 255)
        zb[yi, xi] = zz
    return img.astype(np.uint8)

os.makedirs(W / "spin_r", exist_ok=True)
Nf = 72
for i in range(Nf):
    Image.fromarray(render(np.radians(i * 360 / Nf))).save(W / "spin_r" / f"f{i:03d}.png")
print("rendered", Nf, "z-buffered frames")
