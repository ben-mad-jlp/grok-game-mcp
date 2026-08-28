"""Multi-view depth FUSION -> closed mesh, from a turnaround sheet's cropped panels.
Each panel is a near-orthographic view of the SAME object. We mask it, depth-estimate it,
back-project to a canonical camera-facing shell, assign per-view outward normals, rotate the
shell to its view azimuth, merge all views, and Poisson-reconstruct a closed surface.

Why Depth Anything (not Depth Pro): we normalize every view to unit scale independently, so
metric depth buys nothing here, and it's GPU-light + dodges the numpy<2 conflict rembg created.

Run in the 4D-Humans venv (GPU ok). Usage:
  python mv_fuse.py <panels_dir> <out.glb>
panels_dir must contain panel_0_front.png panel_1_right.png panel_2_back.png panel_3_threequarter.png
Optional (greatly improves top/bottom cap): panel_4_top.png panel_5_bottom.png
"""
import sys, os, glob
import numpy as np
from PIL import Image

PANELS, OUT = sys.argv[1], sys.argv[2]
import torch
from transformers import pipeline
from rembg import remove
import open3d as o3d

# view azimuth (deg about up-axis Y); plus a mirrored-left from the right view for full coverage
# top/bottom views use a separate elevation rotation (Rx), not azimuth
VIEWS = [
    ("panel_0_front.png", 0.0, False),
    ("panel_1_right.png", 90.0, False),
    ("panel_2_back.png", 180.0, False),
    ("panel_1_right.png", 270.0, True),   # mirror right -> left
]
TOP_BOTTOM = [
    ("panel_4_top.png", -90.0),    # top view: camera looks down (-90 deg pitch)
    ("panel_5_bottom.png", 90.0),  # bottom view: camera looks up (+90 deg pitch)
]
ZSCALE = 0.35   # relief protrusion depth relative to unit object size

depth_pipe = pipeline("depth-estimation", model="depth-anything/Depth-Anything-V2-Large-hf",
                      device=0 if torch.cuda.is_available() else -1)

def Ry(deg):
    t = np.radians(deg); c, s = np.cos(t), np.sin(t)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])

def Rx(deg):
    t = np.radians(deg); c, s = np.cos(t), np.sin(t)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])

def process_panel(path, mirror):
    pil = Image.open(path).convert("RGBA")
    cut = remove(pil)
    alpha = np.array(cut)[:, :, 3]
    rgb = np.array(pil.convert("RGB"))
    H, W = alpha.shape
    d = np.array(depth_pipe(Image.fromarray(rgb))["depth"], dtype=np.float32)
    d = (d - d.min()) / (d.max() - d.min() + 1e-8)
    fg = alpha >= 128
    ys, xs = np.where(fg)
    if len(xs) == 0:
        return None, None
    cx, cy = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2
    span = max(xs.max() - xs.min(), ys.max() - ys.min())
    X = (xs - cx) / span
    Y = -(ys - cy) / span
    Z = (d[ys, xs] - 0.5) * ZSCALE
    if mirror:
        X = -X
    return np.stack([X, Y, Z], axis=1), np.tile(np.array([0, 0, 1.0]), (len(xs), 1))

all_pts, all_nrm = [], []
for fname, az, mirror in VIEWS:
    path = os.path.join(PANELS, fname)
    pil = Image.open(path).convert("RGBA")
    # foreground mask
    cut = remove(pil)
    alpha = np.array(cut)[:, :, 3]
    rgb = np.array(pil.convert("RGB"))
    H, W = alpha.shape
    # relative depth (near=large after our convention)
    d = np.array(depth_pipe(Image.fromarray(rgb))["depth"], dtype=np.float32)
    d = (d - d.min()) / (d.max() - d.min() + 1e-8)   # 0..1, near=1
    fg = alpha >= 128
    ys, xs = np.where(fg)
    if len(xs) == 0:
        continue
    # normalize image coords to unit (center, scale by fg bbox max extent)
    cx, cy = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2
    span = max(xs.max() - xs.min(), ys.max() - ys.min())
    X = (xs - cx) / span                 # right
    Y = -(ys - cy) / span                # up
    Z = (d[ys, xs] - 0.5) * ZSCALE       # protrude toward +Z (camera)
    if mirror:
        X = -X
    pts = np.stack([X, Y, Z], axis=1)
    nrm = np.tile(np.array([0, 0, 1.0]), (len(pts), 1))   # canonical: surface faces +Z
    R = Ry(az)
    pts = pts @ R.T
    nrm = nrm @ R.T
    all_pts.append(pts); all_nrm.append(nrm)
    print(f"view {fname} az={az} mirror={mirror}: {len(pts)} pts")

for fname, pitch in TOP_BOTTOM:
    path = os.path.join(PANELS, fname)
    if not os.path.exists(path):
        print(f"skip missing {fname}")
        continue
    pil = Image.open(path).convert("RGBA")
    cut = remove(pil)
    alpha = np.array(cut)[:, :, 3]
    rgb = np.array(pil.convert("RGB"))
    H, W = alpha.shape
    d = np.array(depth_pipe(Image.fromarray(rgb))["depth"], dtype=np.float32)
    d = (d - d.min()) / (d.max() - d.min() + 1e-8)
    fg = alpha >= 128
    ys, xs = np.where(fg)
    if len(xs) == 0:
        continue
    cx, cy = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2
    span = max(xs.max() - xs.min(), ys.max() - ys.min())
    X = (xs - cx) / span
    Y = -(ys - cy) / span
    Z = (d[ys, xs] - 0.5) * ZSCALE
    pts = np.stack([X, Y, Z], axis=1)
    # for top/bottom: camera-facing +Z becomes the up/down axis
    # rotate so the "protrusion" direction aligns with world Y (up/down)
    nrm = np.tile(np.array([0, 0, 1.0]), (len(pts), 1))
    R = Rx(pitch)
    pts = pts @ R.T
    nrm = nrm @ R.T
    all_pts.append(pts); all_nrm.append(nrm)
    print(f"view {fname} pitch={pitch}: {len(pts)} pts")

# BALANCE per-view density: downsample EACH view to the same voxel size before merging, so a
# wide top/bottom panel (many px) doesn't dominate a small front panel (few px). All views are
# already normalized to unit size, so equal voxel density ~= equal surface contribution.
bal_pts, bal_nrm = [], []
for pts, nrm in zip(all_pts, all_nrm):
    c = o3d.geometry.PointCloud()
    c.points = o3d.utility.Vector3dVector(pts)
    c.normals = o3d.utility.Vector3dVector(nrm)
    c = c.voxel_down_sample(voxel_size=0.012)
    bal_pts.append(np.asarray(c.points)); bal_nrm.append(np.asarray(c.normals))
    print(f"  balanced view -> {len(c.points)} pts")
P = np.concatenate(bal_pts); N = np.concatenate(bal_nrm)
print(f"merged cloud (balanced): {len(P)} pts")

pcd = o3d.geometry.PointCloud()
pcd.points = o3d.utility.Vector3dVector(P)
pcd.normals = o3d.utility.Vector3dVector(N)
# outlier cleanup so Poisson isn't dominated by stray points
pcd = pcd.voxel_down_sample(voxel_size=0.01)
pcd, _ = pcd.remove_statistical_outlier(nb_neighbors=20, std_ratio=2.0)

mesh, dens = o3d.geometry.TriangleMesh.create_from_point_cloud_poisson(pcd, depth=8)
# trim low-density (ballooned) regions
dens = np.asarray(dens)
mesh.remove_vertices_by_mask(dens < np.quantile(dens, 0.05))
mesh.compute_vertex_normals()

v = np.asarray(mesh.vertices); f = np.asarray(mesh.triangles)
print(f"poisson mesh: {len(v)} verts {len(f)} faces")
import trimesh
tm = trimesh.Trimesh(vertices=v, faces=f, process=True)
tm.export(OUT)
print("FUSED", OUT)
