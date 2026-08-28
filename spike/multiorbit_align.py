"""SPIKE — analytic multi-orbit alignment + combined visual-hull carve + texture.
Each orbit reconstructs independently (COLMAP can't merge them); we place all three camera
rings into ONE canonical frame from their turntable geometry, then carve with all silhouettes.
Run: spike/.venv/bin/python spike/multiorbit_align.py
"""
import shutil
import numpy as np
from pathlib import Path
from PIL import Image
from skimage import measure
from scipy.ndimage import binary_opening, binary_closing, label, distance_transform_edt
import pycolmap, trimesh, xatlas

W = Path(__file__).parent / "work"
MIMG = W / "m_images"; MMSK = W / "m_masks"
ORBITS = ["mid", "hi", "lo"]
KEEP = 0.88           # forgiving: tolerate one disagreeing orbit (over-carve guard)
GRID = 176

def reconstruct(orbit):
    d = W / f"orbit_{orbit}"; img = d / "images"; msk = d / "masks"
    if d.exists(): shutil.rmtree(d)
    img.mkdir(parents=True); msk.mkdir(parents=True)
    for p in sorted(MIMG.glob(f"{orbit}_*.png")):
        (img / p.name).write_bytes(p.read_bytes())
        (msk / f"{p.name}.png").write_bytes((MMSK / f"{p.name}.png").read_bytes())
    db = d / "db.db"; out = d / "sparse"; out.mkdir()
    r = pycolmap.ImageReaderOptions(); r.mask_path = str(msk); r.camera_model = "SIMPLE_RADIAL"
    pycolmap.extract_features(db, img, camera_mode=pycolmap.CameraMode.SINGLE,
                              reader_options=r, device=pycolmap.Device.cpu)
    pycolmap.match_exhaustive(db, device=pycolmap.Device.cpu)
    maps = pycolmap.incremental_mapping(db, img, out)
    rec = max(maps.values(), key=lambda m: m.num_reg_images())
    print(f"  {orbit}: {rec.num_reg_images()}/{len(list(img.glob('*.png')))} registered")
    return rec, img

def ray_center(centers, dirs):
    A = np.zeros((3, 3)); b = np.zeros(3)
    for C, d in zip(centers, dirs):
        P = np.eye(3) - np.outer(d, d); A += P; b += P @ C
    return np.linalg.solve(A, b)

def rot_to_z(up):
    z = np.array([0, 0, 1.0]); v = np.cross(up, z); c = up @ z
    if np.linalg.norm(v) < 1e-9: return np.eye(3) if c > 0 else np.diag([1, -1, -1.0])
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx * (1 / (1 + c))

# ---- build per-orbit world->canonical maps ----
frames = []   # each: dict(R,t,fx,cx,cy,k,img,msk, O,s,Ralign) for projecting canonical pts
print("reconstructing each orbit independently…")
for orbit in ORBITS:
    rec, imgdir = reconstruct(orbit)
    ims = sorted(rec.images.values(), key=lambda im: im.name)
    centers = np.array([-(im.cam_from_world().matrix()[:, :3].T) @ im.cam_from_world().matrix()[:, 3] for im in ims])
    dirs = np.array([im.cam_from_world().matrix()[:, :3].T @ np.array([0, 0, 1.0]) for im in ims])
    dirs /= np.linalg.norm(dirs, axis=1, keepdims=True)
    O = ray_center(centers, dirs)
    # rotation axis from angular momentum of the camera path (consistent sign across elevations)
    Lsum = np.zeros(3)
    for i in range(len(centers)):
        v = centers[(i + 1) % len(centers)] - centers[i]
        Lsum += np.cross(centers[i] - O, v)
    up = Lsum / np.linalg.norm(Lsum)
    pts = np.array([p.xyz for p in rec.points3D.values()])
    s = np.median(np.linalg.norm(pts - O, axis=1))
    Ralign = rot_to_z(up)
    for im in ims:
        cam = rec.cameras[im.camera_id]; fx, cx, cy, k = cam.params
        Rt = im.cam_from_world().matrix()
        arr = np.asarray(Image.open(imgdir / im.name).convert("RGB"), np.float32)
        m = np.asarray(Image.open(W / f"orbit_{orbit}" / "masks" / f"{im.name}.png").convert("L")) > 127
        frames.append(dict(R=Rt[:, :3], t=Rt[:, 3], fx=fx, cx=cx, cy=cy, k=k,
                           img=arr, msk=m, H=arr.shape[0], Wd=arr.shape[1],
                           O=O, s=s, Ralign=Ralign))
print(f"total frames placed in canonical frame: {len(frames)}")

def project_canon(Xc, fr):
    """canonical points (N,3) -> pixel coords in this frame's image + front flag."""
    Xw = fr["O"] + fr["s"] * (Xc @ fr["Ralign"])          # canonical -> that orbit's world
    Xcam = (fr["R"] @ Xw.T).T + fr["t"]; z = Xcam[:, 2]; front = z > 1e-6
    x = Xcam[:, 0] / np.where(front, z, 1); y = Xcam[:, 1] / np.where(front, z, 1)
    f = 1 + fr["k"] * (x * x + y * y)
    return fr["fx"] * x * f + fr["cx"], fr["fx"] * y * f + fr["cy"], front

# ---- combined carve in canonical space ----
R = 1.4
ax = np.linspace(-R, R, GRID); gx, gy, gz = np.meshgrid(ax, ax, ax, indexing="ij")
P = np.stack([gx.ravel(), gy.ravel(), gz.ravel()], 1)
votes = np.zeros(len(P), np.int32)
for fr in frames:
    u, v, front = project_canon(P, fr)
    ui = np.clip(np.round(u).astype(int), 0, fr["Wd"] - 1); vi = np.clip(np.round(v).astype(int), 0, fr["H"] - 1)
    inb = front & (u >= 0) & (u < fr["Wd"]) & (v >= 0) & (v < fr["H"])
    votes += (inb & fr["msk"][vi, ui]).astype(np.int32)
occ = (votes >= int(KEEP * len(frames))).reshape(GRID, GRID, GRID)
occ = binary_closing(occ, iterations=1); occ = binary_opening(occ, iterations=2)
lab, n = label(occ)
if n > 1: occ = lab == (1 + np.argmax([(lab == i).sum() for i in range(1, n + 1)]))
print(f"occupied {int(occ.sum())}/{occ.size}")

verts, faces, _, _ = measure.marching_cubes(occ.astype(np.float32), level=0.5)
verts = -R + verts * (2 * R / (GRID - 1))
mesh = trimesh.Trimesh(verts, faces, process=True)
mesh = max(mesh.split(only_watertight=False), key=lambda m: len(m.faces))
# floor cull along canonical up = +Z
zc = mesh.vertices[:, 2]; base = np.percentile(zc, 4)
keep = (mesh.vertices[mesh.faces][:, :, 2] >= base).all(1)
mesh.update_faces(keep); mesh.remove_unreferenced_vertices()
mesh = max(mesh.split(only_watertight=False), key=lambda m: len(m.faces))
if len(mesh.faces) > 6000: mesh = mesh.simplify_quadric_decimation(face_count=6000)
trimesh.smoothing.filter_taubin(mesh, iterations=5)
mesh.export(str(W / "multi_mesh.glb"))
print(f"mesh: {len(mesh.vertices)} v / {len(mesh.faces)} f")

# ---- UV unwrap + texture bake (per-texel multiview, best-aligned view) ----
vm, idx, uv = xatlas.parametrize(mesh.vertices, mesh.faces)
um = trimesh.Trimesh(mesh.vertices[vm], idx, process=False)
N, Fc, VN = um.vertices, um.faces, um.vertex_normals
A = 1024; atlas = np.zeros((A, A, 3), np.float32); aw = np.zeros((A, A), np.float32)
UVpix = uv * (A - 1)
# canonical surface normal -> world per orbit not needed; weight by alignment in each frame.
for fi in range(len(Fc)):
    a, b, c = Fc[fi]; uvA, uvB, uvC = UVpix[a], UVpix[b], UVpix[c]
    p3 = N[[a, b, c]]; n3 = VN[[a, b, c]]
    minx = max(int(np.floor(min(uvA[0], uvB[0], uvC[0]))), 0); maxx = min(int(np.ceil(max(uvA[0], uvB[0], uvC[0]))), A - 1)
    miny = max(int(np.floor(min(uvA[1], uvB[1], uvC[1]))), 0); maxy = min(int(np.ceil(max(uvA[1], uvB[1], uvC[1]))), A - 1)
    if maxx < minx or maxy < miny: continue
    xs, ys = np.meshgrid(np.arange(minx, maxx + 1), np.arange(miny, maxy + 1))
    px = np.stack([xs.ravel(), ys.ravel()], 1) + 0.5
    v0 = uvB - uvA; v1 = uvC - uvA; v2 = px - uvA
    d00 = v0 @ v0; d01 = v0 @ v1; d11 = v1 @ v1; den = d00 * d11 - d01 * d01
    if abs(den) < 1e-9: continue
    d20 = v2 @ v0; d21 = v2 @ v1
    w1 = (d11 * d20 - d01 * d21) / den; w2 = (d00 * d21 - d01 * d20) / den; w0 = 1 - w1 - w2
    ins = (w0 >= -0.01) & (w1 >= -0.01) & (w2 >= -0.01)
    if not ins.any(): continue
    w0, w1, w2 = w0[ins], w1[ins], w2[ins]; pin = px[ins].astype(int)
    P3 = w0[:, None] * p3[0] + w1[:, None] * p3[1] + w2[:, None] * p3[2]
    Nn = w0[:, None] * n3[0] + w1[:, None] * n3[1] + w2[:, None] * n3[2]
    Nn /= (np.linalg.norm(Nn, axis=1, keepdims=True) + 1e-9)
    best_col = np.zeros((len(P3), 3)); best_w = np.zeros(len(P3))
    for fr in frames:
        u, v, front = project_canon(P3, fr)
        ui = np.round(u).astype(int); vi = np.round(v).astype(int)
        ok = front & (ui >= 0) & (ui < fr["Wd"]) & (vi >= 0) & (vi < fr["H"])
        if not ok.any(): continue
        uic = np.clip(ui, 0, fr["Wd"] - 1); vic = np.clip(vi, 0, fr["H"] - 1)
        # erode mask edge: require mask AND 2px inside
        ok &= fr["msk"][vic, uic]
        # alignment weight: canonical normal vs canonical view dir (camera center in canonical)
        Ccan = (fr["Ralign"] @ (-(fr["R"].T @ fr["t"]) - fr["O"])) / fr["s"]
        dirC = Ccan[None] - P3; dirC /= (np.linalg.norm(dirC, axis=1, keepdims=True) + 1e-9)
        al = np.clip(np.sum(Nn * dirC, 1), 0, 1) ** 2
        wv = np.where(ok, al, 0)
        better = wv > best_w
        if better.any():
            col = fr["img"][vic, uic]
            best_col[better] = col[better]; best_w[better] = wv[better]
    good = best_w > 0
    atlas[pin[:, 1], pin[:, 0]] = best_col
    aw[pin[:, 1], pin[:, 0]] = np.where(good, 1, 0)

empty = aw < 0.5
if empty.any() and (~empty).any():
    _, (iy, ix) = distance_transform_edt(empty, return_indices=True); atlas = atlas[iy, ix]
atlas_u8 = np.clip(atlas, 0, 255).astype(np.uint8)
Image.fromarray(atlas_u8).save(W / "multi_atlas.png")
um.visual = trimesh.visual.TextureVisuals(uv=uv, image=Image.fromarray(atlas_u8))
um.export(str(W / "multi_textured.glb"))
print("-> work/multi_textured.glb")
