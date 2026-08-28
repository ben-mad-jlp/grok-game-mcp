"""Depth map -> back-projected relief mesh (GLB) with the source image projected as texture.
Single-view => 2.5D relief (front surface only), NOT a closed model. Run in UniRig/bpy venv.

  python depth_to_relief.py <depth.npy> <meta.json> <source_image> <out.glb> [stride] [zscale]

stride  = pixel step for mesh grid (downsample; 4 keeps it light). zscale tunes relief depth.
Back-projection (pinhole):  X=(u-cx)*Z/f,  Y=(v-cy)*Z/f,  with f = meta focal_px.
For Depth Anything (relative depth) the absolute scale is arbitrary; zscale + a depth clamp shape it.
"""
import sys, json
import numpy as np
import bpy

import os
from PIL import Image
DEPTH, META, IMG, OUT = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
STRIDE = int(sys.argv[5]) if len(sys.argv) > 5 else 4
ZSCALE = float(sys.argv[6]) if len(sys.argv) > 6 else 1.0
MASK = os.environ.get("RELIEF_MASK")            # optional foreground mask (white=keep); cull background
# cull a face when its corners span a relative depth jump > GAP (silhouette/discontinuity).
# also drop the far background plane beyond BG_PCT percentile of depth.
GAP = float(os.environ.get("RELIEF_GAP", "0.04"))
BG_PCT = float(os.environ.get("RELIEF_BG_PCT", "85"))

depth = np.load(DEPTH)
meta = json.load(open(META))
H, W = depth.shape
f = meta.get("focal_px") or (0.7 * max(W, H))
cx, cy = W / 2.0, H / 2.0

# robust depth clamp (drop background outliers that blow up the back-projection)
flat = depth.reshape(-1)
lo, hi = np.percentile(flat, 2), np.percentile(flat, 98)
depth = np.clip(depth, lo, hi)

# sample grid
us = np.arange(0, W, STRIDE)
vs = np.arange(0, H, STRIDE)
gw, gh = len(us), len(vs)
bg_thresh = np.percentile(depth, BG_PCT)
mask = None
if MASK:
    m = Image.open(MASK).convert("L").resize((W, H))
    mask = np.array(m)
verts = []
uvs = []
gz = np.zeros((gh, gw), dtype=np.float32)   # grid depth, for discontinuity test
gfg = np.ones((gh, gw), dtype=bool)         # grid foreground flag
for ri, vi in enumerate(vs):
    for ci, ui in enumerate(us):
        Z = float(depth[vi, ui]) * ZSCALE
        gz[ri, ci] = depth[vi, ui]
        if mask is not None:
            gfg[ri, ci] = mask[vi, ui] >= 128
        X = (ui - cx) * Z / f
        Y = (vi - cy) * Z / f
        # Blender z-up: image x -> X, image y(down) -> -Z(up), depth -> Y(into screen)
        verts.append((X, Z, -Y))
        uvs.append((ui / W, 1.0 - vi / H))

faces = []
culled = 0
for r in range(gh - 1):
    for c in range(gw - 1):
        a = r * gw + c; b = a + 1; d = a + gw; e = d + 1
        zz = [gz[r, c], gz[r, c + 1], gz[r + 1, c], gz[r + 1, c + 1]]
        zmin, zmax = min(zz), max(zz)
        # cull: any corner outside mask, silhouette/discontinuity, or far background plane
        if not (gfg[r, c] and gfg[r, c + 1] and gfg[r + 1, c] and gfg[r + 1, c + 1]):
            culled += 1
            continue
        if (zmax - zmin) / max(zmin, 1e-6) > GAP or zmin > bg_thresh:
            culled += 1
            continue
        faces.append((a, b, e, d))
print(f"faces kept={len(faces)} culled={culled} (gap>{GAP}, bg>{BG_PCT}pct={bg_thresh:.2f})")

bpy.ops.wm.read_factory_settings(use_empty=True)
mesh = bpy.data.meshes.new("relief"); obj = bpy.data.objects.new("relief", mesh)
bpy.context.collection.objects.link(obj)
mesh.from_pydata(verts, [], faces)
mesh.update()
# UVs
uvl = mesh.uv_layers.new(name="uv")
for poly in mesh.polygons:
    for li in poly.loop_indices:
        vidx = mesh.loops[li].vertex_index
        uvl.data[li].uv = uvs[vidx]
# light cleanup: recalc normals, optional smooth
mesh.validate()
for p in mesh.polygons:
    p.use_smooth = True
# drop loose (orphaned) verts left by face culling so they don't skew centering/scale
bpy.context.view_layer.objects.active = obj
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='SELECT')
bpy.ops.mesh.delete_loose()
bpy.ops.object.mode_set(mode='OBJECT')

# project the source image as the texture
mat = bpy.data.materials.new("relief_mat"); mat.use_nodes = True
nt = mat.node_tree
tex = nt.nodes.new("ShaderNodeTexImage")
tex.image = bpy.data.images.load(IMG)
bsdf = nt.nodes.get("Principled BSDF")
nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
obj.data.materials.append(mat)

# center + normalize scale so it imports at a sane size
bb = [obj.matrix_world @ v.co for v in mesh.vertices]
import mathutils
ctr = sum(bb, mathutils.Vector()) / len(bb)
ext = max((max(v[i] for v in bb) - min(v[i] for v in bb)) for i in range(3)) or 1.0
for v in mesh.vertices:
    v.co = (v.co - ctr) / ext

bpy.ops.object.select_all(action='SELECT')
bpy.ops.export_scene.gltf(filepath=OUT, export_format='GLB')
print(f"RELIEF {OUT}  grid={gw}x{gh} verts={len(verts)} f={f:.1f} zscale={ZSCALE}")
