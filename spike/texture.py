"""SPIKE — texture projection: bake color onto the carved mesh by projecting the
registered orbit frames. Per-vertex color = normal-weighted blend of the front-facing
views where the vertex lands inside the (eroded) mask. CPU-only. Output: colored GLB + GIF.
Run: spike/.venv/bin/python spike/texture.py
"""
import numpy as np, os
from pathlib import Path
from PIL import Image
import pycolmap, trimesh
from skimage.morphology import binary_erosion, disk
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

W = Path(__file__).parent / "work"
rec = pycolmap.Reconstruction(str(W / "sparse" / "0"))
mesh = trimesh.load(str(W / "hull_smooth.glb"), force="mesh")
V = mesh.vertices.view(np.ndarray)
Nrm = mesh.vertex_normals.view(np.ndarray)
nV = len(V)

# Precompute per-view: rotation, cam center, intrinsics, eroded mask, image pixels.
views = []
for im in rec.images.values():
    cam = rec.cameras[im.camera_id]
    fx, cx, cy, k = cam.params
    Rt = im.cam_from_world().matrix()           # (3,4) world->cam
    R, t = Rt[:, :3], Rt[:, 3]
    C = -R.T @ t                                  # camera center in world
    img = np.asarray(Image.open(W / "images" / im.name).convert("RGB"), dtype=np.float32)
    msk = np.asarray(Image.open(W / "masks" / f"{im.name}.png").convert("L")) > 127
    msk = binary_erosion(msk, disk(4))            # pull off green silhouette edge
    views.append(dict(R=R, t=t, C=C, fx=fx, cx=cx, cy=cy, k=k, img=img, msk=msk,
                      H=img.shape[0], Wd=img.shape[1]))

acc = np.zeros((nV, 3), np.float64)
wsum = np.zeros(nV, np.float64)

def sample_bilinear(img, u, v):
    x0 = np.floor(u).astype(int); y0 = np.floor(v).astype(int)
    x1 = np.clip(x0 + 1, 0, img.shape[1] - 1); y1 = np.clip(y0 + 1, 0, img.shape[0] - 1)
    x0 = np.clip(x0, 0, img.shape[1] - 1); y0 = np.clip(y0, 0, img.shape[0] - 1)
    fx = (u - x0)[:, None]; fy = (v - y0)[:, None]
    return (img[y0, x0] * (1 - fx) * (1 - fy) + img[y0, x1] * fx * (1 - fy)
            + img[y1, x0] * (1 - fx) * fy + img[y1, x1] * fx * fy)

for vw in views:
    Xc = (vw["R"] @ V.T).T + vw["t"]              # (nV,3) cam coords
    z = Xc[:, 2]
    front = z > 1e-6
    x = Xc[:, 0] / np.where(front, z, 1); y = Xc[:, 1] / np.where(front, z, 1)
    r2 = x * x + y * y; f = 1 + vw["k"] * r2
    u = vw["fx"] * x * f + vw["cx"]; v = vw["fx"] * y * f + vw["cy"]
    ui = np.round(u).astype(int); vi = np.round(v).astype(int)
    inb = front & (ui >= 0) & (ui < vw["Wd"]) & (vi >= 0) & (vi < vw["H"])
    uu = np.clip(ui, 0, vw["Wd"] - 1); vv = np.clip(vi, 0, vw["H"] - 1)
    visible = inb & vw["msk"][vv, uu]
    # weight: how head-on the camera faces this vertex (normal · dir-to-camera)
    dirC = vw["C"][None, :] - V; dirC /= (np.linalg.norm(dirC, axis=1, keepdims=True) + 1e-9)
    align = np.sum(Nrm * dirC, axis=1)
    wgt = np.clip(align, 0, 1) ** 3
    use = visible & (wgt > 0.02)
    if not use.any():
        continue
    col = sample_bilinear(vw["img"], u[use], v[use])
    acc[use] += col * wgt[use][:, None]
    wsum[use] += wgt[use]

# vertices that never got a sample: fill from nearest colored neighbor via mean
colored = wsum > 0
vcol = np.full((nV, 3), 150.0)
vcol[colored] = acc[colored] / wsum[colored][:, None]
print(f"colored {colored.sum()}/{nV} vertices ({100*colored.mean():.0f}%)")
if (~colored).any() and colored.any():
    vcol[~colored] = vcol[colored].mean(0)

vcol_u8 = np.clip(vcol, 0, 255).astype(np.uint8)
mesh.visual = trimesh.visual.ColorVisuals(
    mesh, vertex_colors=np.concatenate([vcol_u8, np.full((nV, 1), 255, np.uint8)], 1))
mesh.export(str(W / "hull_textured.glb"))
print("-> work/hull_textured.glb")

# spinning GIF with the baked colors
fcol = vcol_u8[mesh.faces].mean(1) / 255.0
Vp = V - V.mean(0); Vp /= np.abs(Vp).max(); tris = Vp[mesh.faces]
os.makedirs(W / "spin_tex", exist_ok=True)
Nf = 72
for i in range(Nf):
    fig = plt.figure(figsize=(4, 4)); ax = fig.add_subplot(111, projection="3d")
    pc = Poly3DCollection(tris, facecolors=fcol, edgecolor=(0, 0, 0, 0), linewidth=0)
    ax.add_collection3d(pc)
    ax.set_xlim(-.9, .9); ax.set_ylim(-.9, .9); ax.set_zlim(-.9, .9)
    ax.view_init(elev=18, azim=i * 360 / Nf); ax.set_axis_off(); fig.subplots_adjust(0, 0, 1, 1)
    fig.savefig(W / "spin_tex" / f"f{i:03d}.png", dpi=110, facecolor="white"); plt.close(fig)
print("rendered colored spin frames")
