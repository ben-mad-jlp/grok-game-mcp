"""SPIKE — reusable single-orbit pipeline. Reads <workdir>/images/*.png, builds the
textured GLB. mask -> sparse -> carve -> unwrap -> best-view texture bake.
Run: spike/.venv/bin/python spike/pipeline.py <workdir>
"""
import sys, shutil
from pathlib import Path
import numpy as np
from PIL import Image
from skimage import measure
from skimage.morphology import erosion, disk
from scipy.ndimage import binary_opening, binary_closing, label, distance_transform_edt
import pycolmap, trimesh, xatlas

WD = Path(sys.argv[1])
IMG = WD / "images"; MSK = WD / "masks"; OUT = WD / "sparse"; DB = WD / "db.db"
GRID = 200; KEEP = 0.97

def green_mask(arr):
    r, g, b = arr[..., 0].astype(int), arr[..., 1].astype(int), arr[..., 2].astype(int)
    green = (g > 90) & (g - r > 35) & (g - b > 35)
    lab, n = label(green)
    border = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))); border.discard(0)
    return (~np.isin(lab, list(border)))

# ---- masks ----
MSK.mkdir(exist_ok=True)
files = sorted(p.name for p in IMG.glob("*.png"))
for f in files:
    m = green_mask(np.asarray(Image.open(IMG / f).convert("RGB")))
    Image.fromarray((m * 255).astype(np.uint8)).save(MSK / f"{f}.png")
print(f"masked {len(files)}")

# ---- sparse ----
if DB.exists(): DB.unlink()
if OUT.exists(): shutil.rmtree(OUT)
OUT.mkdir(parents=True)
r = pycolmap.ImageReaderOptions(); r.mask_path = str(MSK); r.camera_model = "SIMPLE_RADIAL"
pycolmap.extract_features(DB, IMG, camera_mode=pycolmap.CameraMode.SINGLE, reader_options=r, device=pycolmap.Device.cpu)
pycolmap.match_exhaustive(DB, device=pycolmap.Device.cpu)
maps = pycolmap.incremental_mapping(DB, IMG, OUT)
rec = max(maps.values(), key=lambda m: m.num_reg_images())
print(f"registered {rec.num_reg_images()}/{len(files)} ({100*rec.num_reg_images()/len(files):.0f}%)")

# ---- per-view cache ----
views = []
for im in rec.images.values():
    cam = rec.cameras[im.camera_id]; fx, cx, cy, k = cam.params
    Rt = im.cam_from_world().matrix(); R, t = Rt[:, :3], Rt[:, 3]
    arr = np.asarray(Image.open(IMG / im.name).convert("RGB"), np.float32)
    msk = np.asarray(Image.open(MSK / f"{im.name}.png").convert("L")) > 127
    views.append(dict(R=R, t=t, C=-R.T @ t, fx=fx, cx=cx, cy=cy, k=k, img=arr,
                      msk=msk, msk_tex=erosion(msk, disk(5)), H=arr.shape[0], Wd=arr.shape[1]))

def project(P, vw):
    Xc = (vw["R"] @ P.T).T + vw["t"]; z = Xc[:, 2]; front = z > 1e-6
    x = Xc[:, 0] / np.where(front, z, 1); y = Xc[:, 1] / np.where(front, z, 1)
    f = 1 + vw["k"] * (x * x + y * y)
    return vw["fx"] * x * f + vw["cx"], vw["fx"] * y * f + vw["cy"], front

# up axis from camera ring
Cs = np.array([vw["C"] for vw in views]); _, _, Vt = np.linalg.svd(Cs - Cs.mean(0)); up = Vt[2]
pts = np.array([p.xyz for p in rec.points3D.values()])
if np.dot(pts.mean(0) - Cs.mean(0), up) < 0: up = -up
up /= np.linalg.norm(up)

# ---- carve ----
lo, hi = pts.min(0), pts.max(0); c = (lo + hi) / 2; ext = (hi - lo) * 1.15; lo, hi = c - ext / 2, c + ext / 2
ax = [np.linspace(lo[i], hi[i], GRID) for i in range(3)]
gx, gy, gz = np.meshgrid(*ax, indexing="ij"); P = np.stack([gx.ravel(), gy.ravel(), gz.ravel()], 1)
votes = np.zeros(len(P), np.int32)
for vw in views:
    u, v, front = project(P, vw)
    ui = np.clip(np.round(u).astype(int), 0, vw["Wd"] - 1); vi = np.clip(np.round(v).astype(int), 0, vw["H"] - 1)
    inb = front & (u >= 0) & (u < vw["Wd"]) & (v >= 0) & (v < vw["H"])
    votes += (inb & vw["msk"][vi, ui]).astype(np.int32)
occ = votes.reshape(GRID, GRID, GRID) >= int(KEEP * len(views))
occ = binary_closing(occ, iterations=1); occ = binary_opening(occ, iterations=2)
lab2, n = label(occ)
if n > 1: occ = lab2 == (1 + np.argmax([(lab2 == i).sum() for i in range(1, n + 1)]))
verts, faces, _, _ = measure.marching_cubes(occ.astype(np.float32), level=0.5)
verts = lo + verts * ((hi - lo) / (GRID - 1))
mesh = trimesh.Trimesh(verts, faces, process=True)
mesh = max(mesh.split(only_watertight=False), key=lambda m: len(m.faces))
pu = mesh.vertices @ up; base = np.percentile(pu, 4)
keep = (pu[mesh.faces] >= base).all(1); mesh.update_faces(keep); mesh.remove_unreferenced_vertices()
mesh = max(mesh.split(only_watertight=False), key=lambda m: len(m.faces))
if len(mesh.faces) > 6000: mesh = mesh.simplify_quadric_decimation(face_count=6000)
trimesh.smoothing.filter_taubin(mesh, iterations=5)
print(f"mesh {len(mesh.vertices)}v/{len(mesh.faces)}f")

# ---- unwrap + BEST-VIEW texture bake ----
vm, idx, uv = xatlas.parametrize(mesh.vertices, mesh.faces)
um = trimesh.Trimesh(mesh.vertices[vm], idx, process=False)
N, Fc, VN = um.vertices, um.faces, um.vertex_normals
A = 1024; atlas = np.zeros((A, A, 3), np.float32); aw = np.zeros((A, A), np.float32); UVp = uv * (A - 1)
for fi in range(len(Fc)):
    a, b, cc = Fc[fi]; uA, uB, uC = UVp[a], UVp[b], UVp[cc]; p3 = N[[a, b, cc]]; n3 = VN[[a, b, cc]]
    mnx = max(int(np.floor(min(uA[0], uB[0], uC[0]))), 0); mxx = min(int(np.ceil(max(uA[0], uB[0], uC[0]))), A - 1)
    mny = max(int(np.floor(min(uA[1], uB[1], uC[1]))), 0); mxy = min(int(np.ceil(max(uA[1], uB[1], uC[1]))), A - 1)
    if mxx < mnx or mxy < mny: continue
    xs, ys = np.meshgrid(np.arange(mnx, mxx + 1), np.arange(mny, mxy + 1)); px = np.stack([xs.ravel(), ys.ravel()], 1) + 0.5
    v0 = uB - uA; v1 = uC - uA; v2 = px - uA; d00 = v0 @ v0; d01 = v0 @ v1; d11 = v1 @ v1; den = d00 * d11 - d01 * d01
    if abs(den) < 1e-9: continue
    d20 = v2 @ v0; d21 = v2 @ v1; w1 = (d11 * d20 - d01 * d21) / den; w2 = (d00 * d21 - d01 * d20) / den; w0 = 1 - w1 - w2
    ins = (w0 >= -.01) & (w1 >= -.01) & (w2 >= -.01)
    if not ins.any(): continue
    w0, w1, w2 = w0[ins], w1[ins], w2[ins]; pin = px[ins].astype(int)
    P3 = w0[:, None] * p3[0] + w1[:, None] * p3[1] + w2[:, None] * p3[2]
    Nn = w0[:, None] * n3[0] + w1[:, None] * n3[1] + w2[:, None] * n3[2]; Nn /= np.linalg.norm(Nn, axis=1, keepdims=True) + 1e-9
    bc = np.zeros((len(P3), 3)); bw = np.zeros(len(P3))
    for vw in views:
        u, v, front = project(P3, vw); ui = np.round(u).astype(int); vi = np.round(v).astype(int)
        ok = front & (ui >= 0) & (ui < vw["Wd"]) & (vi >= 0) & (vi < vw["H"])
        if not ok.any(): continue
        uic = np.clip(ui, 0, vw["Wd"] - 1); vic = np.clip(vi, 0, vw["H"] - 1); ok &= vw["msk_tex"][vic, uic]
        d = vw["C"][None] - P3; d /= np.linalg.norm(d, axis=1, keepdims=True) + 1e-9
        al = np.clip(np.sum(Nn * d, 1), 0, 1) ** 2; wv = np.where(ok, al, 0); bet = wv > bw
        if bet.any(): bc[bet] = vw["img"][vic, uic][bet]; bw[bet] = wv[bet]
    atlas[pin[:, 1], pin[:, 0]] = bc; aw[pin[:, 1], pin[:, 0]] = (bw > 0)
empty = aw < .5
if empty.any() and (~empty).any():
    _, (iy, ix) = distance_transform_edt(empty, return_indices=True); atlas = atlas[iy, ix]
au = np.clip(atlas, 0, 255).astype(np.uint8); Image.fromarray(au).save(WD / "atlas.png")
um.visual = trimesh.visual.TextureVisuals(uv=uv, image=Image.fromarray(au)); um.export(str(WD / "textured.glb"))
# save up axis for renderer
np.save(WD / "up.npy", up)
print(f"-> {WD/'textured.glb'}")
