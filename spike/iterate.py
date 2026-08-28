"""SPIKE iteration — better geometry + sharp UV-atlas texture + shaded render.
All CPU. Run: spike/.venv/bin/python spike/iterate.py
"""
import numpy as np, os
from pathlib import Path
from PIL import Image
import pycolmap, trimesh, xatlas
from skimage import measure
from skimage.morphology import erosion, disk
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

W = Path(__file__).parent / "work"
rec = pycolmap.Reconstruction(str(W / "sparse" / "0"))

# ---------- per-view cache ----------
views = []
for im in rec.images.values():
    cam = rec.cameras[im.camera_id]; fx, cx, cy, k = cam.params
    Rt = im.cam_from_world().matrix(); R, t = Rt[:, :3], Rt[:, 3]
    C = -R.T @ t
    img = np.asarray(Image.open(W / "images" / im.name).convert("RGB"), np.float32)
    msk = np.asarray(Image.open(W / "masks" / f"{im.name}.png").convert("L")) > 127
    views.append(dict(R=R, t=t, C=C, fx=fx, cx=cx, cy=cy, k=k, img=img,
                      msk_tex=erosion(msk, disk(5)), msk_carve=msk,
                      H=img.shape[0], Wd=img.shape[1]))

def project(P, vw):
    Xc = (vw["R"] @ P.T).T + vw["t"]; z = Xc[:, 2]; front = z > 1e-6
    x = Xc[:, 0] / np.where(front, z, 1); y = Xc[:, 1] / np.where(front, z, 1)
    f = 1 + vw["k"] * (x * x + y * y)
    return vw["fx"] * x * f + vw["cx"], vw["fx"] * y * f + vw["cy"], front

# ---------- up axis = normal of plane through camera centers ----------
Cs = np.array([vw["C"] for vw in views]); Cc = Cs - Cs.mean(0)
_, _, Vt = np.linalg.svd(Cc); up = Vt[2]
# orient: object should be on +up side of the camera ring centroid... pick sign so most
# sparse points are toward +up from cam-ring center (object sits above turntable plane).
pts = np.array([p.xyz for p in rec.points3D.values()])
if np.dot(pts.mean(0) - Cs.mean(0), up) < 0: up = -up

# ---------- carve (higher res, strict) ----------
GRID, KEEP = 200, 0.98
lo, hi = pts.min(0), pts.max(0); c = (lo + hi) / 2; ext = (hi - lo) * 1.15
lo, hi = c - ext / 2, c + ext / 2
ax = [np.linspace(lo[i], hi[i], GRID) for i in range(3)]
gx, gy, gz = np.meshgrid(*ax, indexing="ij")
P = np.stack([gx.ravel(), gy.ravel(), gz.ravel()], 1)
votes = np.zeros(len(P), np.int32)
for vw in views:
    u, v, front = project(P, vw)
    ui = np.clip(np.round(u).astype(int), 0, vw["Wd"] - 1)
    vi = np.clip(np.round(v).astype(int), 0, vw["H"] - 1)
    inb = front & (u >= 0) & (u < vw["Wd"]) & (v >= 0) & (v < vw["H"])
    votes += (inb & vw["msk_carve"][vi, ui]).astype(np.int32)
from scipy.ndimage import binary_opening, binary_closing, label
occ_b = votes.reshape(GRID, GRID, GRID) >= int(KEEP * len(views))
occ_b = binary_closing(occ_b, iterations=1)        # fill pinholes
occ_b = binary_opening(occ_b, iterations=2)        # dissolve thin spikes/protrusions
lab, n = label(occ_b)                              # keep largest blob only
if n > 1:
    occ_b = lab == (1 + np.argmax([(lab == i).sum() for i in range(1, n + 1)]))
occ = occ_b.astype(np.float32)
print(f"occupied {int(occ.sum())}/{occ.size}")

verts, faces, _, _ = measure.marching_cubes(occ, level=0.5)
verts = lo + verts * ((hi - lo) / (GRID - 1))
mesh = trimesh.Trimesh(verts, faces, process=True)
mesh = max(mesh.split(only_watertight=False), key=lambda m: len(m.faces))

# ---------- clip floor along up axis (cull bottom faces; bottom is never seen) ----------
proj_up = mesh.vertices @ up
base = np.percentile(proj_up, 4.0)        # drop lowest 4% (turntable spikes)
keep = (proj_up[mesh.faces] >= base).all(1)
mesh.update_faces(keep); mesh.remove_unreferenced_vertices()
mesh = max(mesh.split(only_watertight=False), key=lambda m: len(m.faces))
print(f"after floor cull: {len(mesh.faces)} faces")

# ---------- decimate + gentle smooth (keep edges) ----------
if len(mesh.faces) > 6000:
    mesh = mesh.simplify_quadric_decimation(face_count=6000)
trimesh.smoothing.filter_taubin(mesh, iterations=5)
mesh.export(str(W / "v2_mesh.glb"))

# ---------- UV unwrap (xatlas) ----------
vm, idx, uv = xatlas.parametrize(mesh.vertices, mesh.faces)
umesh = trimesh.Trimesh(mesh.vertices[vm], idx, process=False)
uvn = uv.copy()
N = umesh.vertices; F = umesh.faces; VN = umesh.vertex_normals

# ---------- bake atlas by rasterizing each face in UV space ----------
A = 1024
atlas = np.zeros((A, A, 3), np.float32); aw = np.zeros((A, A), np.float32)
UVpix = uvn * (A - 1)
for fi in range(len(F)):
    a, b, cc = F[fi]
    uvA, uvB, uvC = UVpix[a], UVpix[b], UVpix[cc]
    p3 = N[[a, b, cc]]; n3 = VN[[a, b, cc]]
    minx = max(int(np.floor(min(uvA[0], uvB[0], uvC[0]))), 0)
    maxx = min(int(np.ceil(max(uvA[0], uvB[0], uvC[0]))), A - 1)
    miny = max(int(np.floor(min(uvA[1], uvB[1], uvC[1]))), 0)
    maxy = min(int(np.ceil(max(uvA[1], uvB[1], uvC[1]))), A - 1)
    if maxx < minx or maxy < miny: continue
    xs, ys = np.meshgrid(np.arange(minx, maxx + 1), np.arange(miny, maxy + 1))
    px = np.stack([xs.ravel(), ys.ravel()], 1) + 0.5
    # barycentric in UV
    v0 = uvB - uvA; v1 = uvC - uvA; v2 = px - uvA
    d00 = v0 @ v0; d01 = v0 @ v1; d11 = v1 @ v1
    d20 = v2 @ v0; d21 = v2 @ v1; den = d00 * d11 - d01 * d01
    if abs(den) < 1e-9: continue
    w1 = (d11 * d20 - d01 * d21) / den; w2 = (d00 * d21 - d01 * d20) / den; w0 = 1 - w1 - w2
    inside = (w0 >= -0.01) & (w1 >= -0.01) & (w2 >= -0.01)
    if not inside.any(): continue
    w0, w1, w2 = w0[inside], w1[inside], w2[inside]
    pxin = px[inside].astype(int)
    P3 = w0[:, None] * p3[0] + w1[:, None] * p3[1] + w2[:, None] * p3[2]
    Nn = w0[:, None] * n3[0] + w1[:, None] * n3[1] + w2[:, None] * n3[2]
    Nn /= (np.linalg.norm(Nn, axis=1, keepdims=True) + 1e-9)
    col = np.zeros((len(P3), 3)); wsum = np.zeros(len(P3))
    for vw in views:
        u, v, front = project(P3, vw)
        ui = np.round(u).astype(int); vi = np.round(v).astype(int)
        ok = front & (ui >= 0) & (ui < vw["Wd"]) & (vi >= 0) & (vi < vw["H"])
        if not ok.any(): continue
        uic = np.clip(ui, 0, vw["Wd"] - 1); vic = np.clip(vi, 0, vw["H"] - 1)
        ok &= vw["msk_tex"][vic, uic]
        if not ok.any(): continue
        d = vw["C"][None] - P3; d /= (np.linalg.norm(d, axis=1, keepdims=True) + 1e-9)
        al = np.clip(np.sum(Nn * d, 1), 0, 1) ** 3
        wv = np.where(ok, al, 0)
        col += vw["img"][vic, uic] * wv[:, None]; wsum += wv
    good = wsum > 0
    col[good] /= wsum[good][:, None]
    atlas[pxin[:, 1], pxin[:, 0]] = col
    aw[pxin[:, 1], pxin[:, 0]] = np.where(good, 1, aw[pxin[:, 1], pxin[:, 0]])

# inpaint empty texels from nearest filled (cheap dilation fill)
from scipy.ndimage import distance_transform_edt
empty = aw < 0.5
if empty.any() and (~empty).any():
    _, (iy, ix) = distance_transform_edt(empty, return_indices=True)
    atlas = atlas[iy, ix]
atlas_img = np.clip(atlas, 0, 255).astype(np.uint8)
Image.fromarray(atlas_img).save(W / "v2_atlas.png")

umesh.visual = trimesh.visual.TextureVisuals(
    uv=uvn, image=Image.fromarray(atlas_img))
umesh.export(str(W / "v2_textured.glb"))
print(f"baked atlas, {(~empty).sum()} texels -> work/v2_textured.glb")

# ---------- shaded turntable render (CPU Lambert, albedo from atlas) ----------
# per-face albedo = atlas sample at face-centroid UV
fc_uv = uvn[F].mean(1); ax_px = np.clip((fc_uv * (A - 1)).astype(int), 0, A - 1)
albedo = atlas_img[ax_px[:, 1], ax_px[:, 0]].astype(np.float32) / 255.0
FN = umesh.face_normals
Vp = N - N.mean(0); s = np.abs(Vp).max(); Vp /= s
tris = Vp[F]
L1 = np.array([0.4, 0.5, 0.75]); L1 /= np.linalg.norm(L1)
L2 = np.array([-0.6, -0.2, 0.3]); L2 /= np.linalg.norm(L2)
os.makedirs(W / "spin_v2", exist_ok=True)
Nf = 72
for i in range(Nf):
    az = np.radians(i * 360 / Nf)
    # rotate light into object frame for consistent lighting as we orbit the view
    sh = 0.30 + 0.75 * np.clip(FN @ L1, 0, 1) + 0.25 * np.clip(FN @ L2, 0, 1)
    fcol = np.clip(albedo * sh[:, None], 0, 1)
    fig = plt.figure(figsize=(4, 4)); axp = fig.add_subplot(111, projection="3d")
    pc = Poly3DCollection(tris, facecolors=fcol, edgecolor=(0, 0, 0, 0), linewidth=0)
    axp.add_collection3d(pc)
    axp.set_xlim(-.85, .85); axp.set_ylim(-.85, .85); axp.set_zlim(-.85, .85)
    axp.view_init(elev=20, azim=i * 360 / Nf); axp.set_axis_off(); fig.subplots_adjust(0, 0, 1, 1)
    fig.savefig(W / "spin_v2" / f"f{i:03d}.png", dpi=110, facecolor=(0.96, 0.96, 0.97)); plt.close(fig)
print("rendered v2 spin")
