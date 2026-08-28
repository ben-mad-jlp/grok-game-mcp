"""CPU z-buffer render of a VERTEX-COLORED glb (TripoSR output). Turntable GIF frames.
Run: spike/.venv/bin/python spike/render_vcol.py <glb> <up: y|z|x>
"""
import numpy as np, sys
from pathlib import Path
from PIL import Image
import trimesh

W = Path(__file__).parent / "work"; RES = 480
m = trimesh.load(sys.argv[1], force="mesh", process=False)
V = np.asarray(m.vertices, float); F = np.asarray(m.faces, int)
VC = np.asarray(m.visual.vertex_colors, float)[:, :3] / 255.0
VN = np.asarray(m.vertex_normals, float)
UP = {"x": [1, 0, 0], "y": [0, 1, 0], "z": [0, 0, 1]}[sys.argv[2] if len(sys.argv) > 2 else "y"]
up = np.array(UP, float); up /= np.linalg.norm(up)
center = (V.max(0) + V.min(0)) / 2; radius = np.linalg.norm(V.max(0) - V.min(0)) * 0.85
e1 = np.cross(up, [1, 0, 0.0]);
if np.linalg.norm(e1) < 1e-6: e1 = np.cross(up, [0, 0, 1.0])
e1 /= np.linalg.norm(e1); e2 = np.cross(up, e1); focal = RES * 1.15

def render(az):
    cp = center + radius * (np.cos(az) * e1 + np.sin(az) * e2) + up * radius * 0.25
    fwd = center - cp; fwd /= np.linalg.norm(fwd); right = np.cross(fwd, up); right /= np.linalg.norm(right)
    camup = np.cross(right, fwd); rel = V - cp
    x = rel @ right; y = rel @ camup; z = rel @ fwd
    S = np.stack([focal * x / z + RES / 2, RES / 2 - focal * y / z], 1)
    Vn = VN @ np.stack([right, camup, -fwd], 1)
    zb = np.full((RES, RES), 1e9); img = np.ones((RES, RES, 3))
    for fi in np.argsort(-z[F].mean(1)):
        a, b, c = F[fi]
        if z[a] <= 0 or z[b] <= 0 or z[c] <= 0: continue
        pa, pb, pc = S[a], S[b], S[c]
        mnx = max(int(np.floor(min(pa[0], pb[0], pc[0]))), 0); mxx = min(int(np.ceil(max(pa[0], pb[0], pc[0]))), RES - 1)
        mny = max(int(np.floor(min(pa[1], pb[1], pc[1]))), 0); mxy = min(int(np.ceil(max(pa[1], pb[1], pc[1]))), RES - 1)
        if mxx < mnx or mxy < mny: continue
        xs, ys = np.meshgrid(np.arange(mnx, mxx + 1), np.arange(mny, mxy + 1)); px = xs.ravel() + .5; py = ys.ravel() + .5
        d = (pb[1] - pc[1]) * (pa[0] - pc[0]) + (pc[0] - pb[0]) * (pa[1] - pc[1])
        if abs(d) < 1e-9: continue
        w0 = ((pb[1] - pc[1]) * (px - pc[0]) + (pc[0] - pb[0]) * (py - pc[1])) / d
        w1 = ((pc[1] - pa[1]) * (px - pc[0]) + (pa[0] - pc[0]) * (py - pc[1])) / d
        w2 = 1 - w0 - w1; ins = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        if not ins.any(): continue
        xi = xs.ravel()[ins]; yi = ys.ravel()[ins]; w0, w1, w2 = w0[ins], w1[ins], w2[ins]
        zz = w0 * z[a] + w1 * z[b] + w2 * z[c]; bet = zz < zb[yi, xi]
        if not bet.any(): continue
        xi, yi, w0, w1, w2 = xi[bet], yi[bet], w0[bet], w1[bet], w2[bet]
        col = w0[:, None] * VC[a] + w1[:, None] * VC[b] + w2[:, None] * VC[c]
        n = w0[:, None] * Vn[a] + w1[:, None] * Vn[b] + w2[:, None] * Vn[c]
        sh = 0.55 + 0.5 * np.clip(n[:, 2], 0, 1)
        zb[yi, xi] = zz[bet]; img[yi, xi] = np.clip(col * sh[:, None], 0, 1)
    return (img * 255).astype(np.uint8)

OUT = W / "spin_triposr"; OUT.mkdir(exist_ok=True)
for i in range(72): Image.fromarray(render(np.radians(i * 5))).save(OUT / f"f{i:03d}.png")
print("done")
