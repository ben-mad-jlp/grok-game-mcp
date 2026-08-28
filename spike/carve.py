"""SPIKE — lighter CPU mesher: shape-from-silhouette (visual hull) voxel carving.
Uses ONLY the COLMAP poses + per-frame masks (no dense MVS, no GPU). Immune to the
photometric inconsistency of synthetic frames. Output: watertight low-poly-ish mesh.
Run: spike/.venv/bin/python spike/carve.py
"""
import numpy as np
from pathlib import Path
from PIL import Image
import pycolmap
from skimage import measure
import trimesh

W = Path(__file__).parent / "work"
GRID = 160          # voxels per axis
KEEP_FRAC = 0.96    # voxel kept if inside silhouette in >= this fraction of views
PAD = 0.15          # bbox padding fraction

rec = pycolmap.Reconstruction(str(W / "sparse" / "0"))

# --- bounding box from sparse points ---
pts = np.array([p.xyz for p in rec.points3D.values()])
lo, hi = pts.min(0), pts.max(0)
c = (lo + hi) / 2; ext = (hi - lo) * (1 + PAD)
lo, hi = c - ext / 2, c + ext / 2
xs = np.linspace(lo[0], hi[0], GRID)
ys = np.linspace(lo[1], hi[1], GRID)
zs = np.linspace(lo[2], hi[2], GRID)
gx, gy, gz = np.meshgrid(xs, ys, zs, indexing="ij")
P = np.stack([gx.ravel(), gy.ravel(), gz.ravel(), np.ones(gx.size)], 0)  # (4,N) homog world
votes = np.zeros(gx.size, dtype=np.int32)
nviews = 0

masks = {}
for im in rec.images.values():
    cam = rec.cameras[im.camera_id]
    fx, cx, cy, k = cam.params  # SIMPLE_RADIAL: f, cx, cy, k
    Rt = im.cam_from_world().matrix()  # (3,4) world->cam
    Xc = Rt @ P                          # (3,N)
    z = Xc[2]
    front = z > 1e-6
    x = Xc[0] / np.where(front, z, 1)
    y = Xc[1] / np.where(front, z, 1)
    r2 = x * x + y * y
    f = 1 + k * r2
    u = (fx * x * f + cx).astype(np.int32)
    v = (fx * y * f + cy).astype(np.int32)
    m = np.asarray(Image.open(W / "masks" / f"{im.name}.png").convert("L"))
    H, Wd = m.shape
    inb = front & (u >= 0) & (u < Wd) & (v >= 0) & (v < H)
    uu = np.clip(u, 0, Wd - 1); vv = np.clip(v, 0, H - 1)
    inside = inb & (m[vv, uu] > 127)
    votes += inside.astype(np.int32)
    nviews += 1

occ = (votes >= int(KEEP_FRAC * nviews)).reshape(GRID, GRID, GRID).astype(np.float32)
print(f"views={nviews} occupied voxels={int(occ.sum())}/{occ.size}")

# --- marching cubes -> mesh ---
verts, faces, normals, _ = measure.marching_cubes(occ, level=0.5)
# voxel index -> world coords
scale = (hi - lo) / (GRID - 1)
verts_world = lo + verts * scale
mesh = trimesh.Trimesh(vertices=verts_world, faces=faces, process=True)
mesh.update_faces(mesh.unique_faces())
mesh.remove_unreferenced_vertices()
# keep largest connected component
comps = mesh.split(only_watertight=False)
if len(comps):
    mesh = max(comps, key=lambda m: len(m.faces))
print(f"raw mesh: {len(mesh.vertices)} verts {len(mesh.faces)} faces, watertight={mesh.is_watertight}")

# decimate toward a low-poly target
target = 8000
if len(mesh.faces) > target:
    mesh = mesh.simplify_quadric_decimation(face_count=target)
mesh.fill_holes()
out = W / "hull.glb"
mesh.export(out)
print(f"decimated: {len(mesh.vertices)} verts {len(mesh.faces)} faces -> {out}")
