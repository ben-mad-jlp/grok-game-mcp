"""SPIKE — toon/ink turntable render: flat cel bands + dark silhouette & crease outlines.
Geometry from a reconstructed (textured) mesh; style applied at RENDER time.
Run: spike/.venv/bin/python spike/render_toon.py [glb] [up: colmap|z]
"""
import numpy as np, sys
from pathlib import Path
from PIL import Image
import trimesh, pycolmap

W = Path(__file__).parent / "work"
RES = 512
GLB = sys.argv[1] if len(sys.argv) > 1 else str(W / "v2_textured.glb")
UPMODE = sys.argv[2] if len(sys.argv) > 2 else "colmap"
mesh = trimesh.load(GLB, force="mesh", process=False)
trimesh.smoothing.filter_taubin(mesh, iterations=10)   # clean normals for stylized shading
V = np.asarray(mesh.vertices, float); F = np.asarray(mesh.faces, int)
FN = np.asarray(mesh.face_normals, float)
VN = np.asarray(mesh.vertex_normals, float)

if UPMODE == "z":
    up = np.array([0, 0, 1.0])
else:
    rec = pycolmap.Reconstruction(str(W / "sparse" / "0"))
    Cs = np.array([-(im.cam_from_world().matrix()[:, :3].T) @ im.cam_from_world().matrix()[:, 3] for im in rec.images.values()])
    _, _, Vt = np.linalg.svd(Cs - Cs.mean(0)); up = Vt[2]
    if np.dot(V.mean(0) - Cs.mean(0), up) < 0: up = -up
up /= np.linalg.norm(up)

center = (V.max(0) + V.min(0)) / 2; radius = np.linalg.norm(V.max(0) - V.min(0)) * 0.9
e1 = np.cross(up, [1, 0, 0.0]);
if np.linalg.norm(e1) < 1e-6: e1 = np.cross(up, [0, 1, 0.0])
e1 /= np.linalg.norm(e1); e2 = np.cross(up, e1); focal = RES * 1.15
BASE = np.array([0.82, 0.66, 0.45])     # warm wood tan
INK = np.array([0.12, 0.09, 0.08])      # dark brown ink

def render(az):
    cp = center + radius * (np.cos(az) * e1 + np.sin(az) * e2) + up * radius * 0.33
    fwd = center - cp; fwd /= np.linalg.norm(fwd)
    right = np.cross(fwd, up); right /= np.linalg.norm(right); camup = np.cross(right, fwd)
    rel = V - cp; x = rel @ right; y = rel @ camup; z = rel @ fwd
    S = np.stack([focal * x / z + RES / 2, RES / 2 - focal * y / z], 1)
    L = -fwd
    zb = np.full((RES, RES), 1e9); fill = np.zeros((RES, RES), bool); shade = np.zeros((RES, RES))
    Vn = VN @ np.stack([right, camup, -fwd], 1)   # vertex normals in camera frame (z toward viewer)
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
        zz = w0 * z[a] + w1 * z[b] + w2 * z[c]
        bet = zz < zb[yi, xi]
        if not bet.any(): continue
        xi, yi, w0, w1, w2 = xi[bet], yi[bet], w0[bet], w1[bet], w2[bet]
        n = w0[:, None] * Vn[a] + w1[:, None] * Vn[b] + w2[:, None] * Vn[c]
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-9
        zb[yi, xi] = zz[bet]; fill[yi, xi] = True
        shade[yi, xi] = np.clip(n[:, 2], 0, 1)        # smooth lambert toward viewer/headlight
    # soft 3-band cel
    cel = np.full((RES, RES), 0.62); cel[shade > 0.33] = 0.80; cel[shade > 0.66] = 1.0
    img = np.ones((RES, RES, 3)); img[fill] = (BASE[None, None] * cel[..., None])[fill]
    # outline = silhouette boundary + big depth steps only (no fake creases on a smooth hull)
    def sh(a, dx, dy): return np.roll(np.roll(a, dy, 0), dx, 0)
    edge = np.zeros((RES, RES), bool)
    for dx, dy in [(1, 0), (-1, 0), (0, 1), (0, -1)]:
        edge |= fill & (~sh(fill, dx, dy))
        edge |= fill & sh(fill, dx, dy) & (np.abs(zb - sh(zb, dx, dy)) > radius * 0.12)
    thick = edge.copy()
    for dx, dy in [(1, 0), (-1, 0), (0, 1), (0, -1)]: thick |= sh(edge, dx, dy) & fill
    img[thick] = INK
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)

OUTD = W / "spin_toon"; OUTD.mkdir(exist_ok=True)
for i in range(72):
    Image.fromarray(render(np.radians(i * 5))).save(OUTD / f"f{i:03d}.png")
print("rendered toon spin")
