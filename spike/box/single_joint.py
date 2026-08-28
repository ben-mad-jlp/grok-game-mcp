"""Single-joint bisection: drive ONLY bone_7 (L upper arm) from SMPL shoulder (joint 16),
everything else pinned at rest. Renders mesh front+side for one frame so we can see where the
arm lands vs where it should. Isolates single-joint transform error from chain accumulation.
Run in UniRig/bpy venv:  python single_joint.py <rigged.glb> <npz> <json> <out.png> [frame]
"""
import sys, json, math, subprocess
import numpy as np, bpy
from mathutils import Vector, Matrix

CHAR, NPZ, JSON_, OUT = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
FR = int(sys.argv[5]) if len(sys.argv) > 5 else 0
CONV = Matrix.Rotation(math.radians(-90.0), 3, 'X')
CHAIN = {16: "bone_7", 18: "bone_8", 20: "bone_9"}  # L shoulder/elbow/wrist -> upper/fore/hand

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=CHAR)
arm = next(o for o in bpy.context.scene.objects if o.type == 'ARMATURE')
mesh = next(o for o in bpy.context.scene.objects if o.type == 'MESH')
for pb in arm.pose.bones:
    pb.rotation_mode = 'QUATERNION'
bpy.context.view_layer.update()
B = {b.name: (arm.matrix_world @ b.matrix_local).to_3x3() for b in arm.data.bones}
for m in B.values():
    m.normalize()

D = json.load(open(JSON_)); PAR = D["parents"]; MOT = D["motion"]
z = np.load(NPZ); go = z["global_orient"]; bp = z["body_pose"]; NJ = 24
L = [Matrix(go[FR, 0].tolist())] + [Matrix(bp[FR, i].tolist()) for i in range(23)]
W = [None] * NJ
for j in range(NJ):
    W[j] = L[j] if PAR[j] < 0 else (W[PAR[j]] @ L[j])

# drive the L arm chain, parent-first
for s in sorted(CHAIN):
    bn = CHAIN[s]
    Wbl = CONV @ W[s] @ CONV.transposed()
    pb = arm.pose.bones[bn]
    bpy.context.view_layer.update()
    head = pb.head.copy()
    pb.matrix = Matrix.Translation(head) @ (Wbl @ B[bn]).to_4x4()
    bpy.context.view_layer.update()
    produced = (pb.tail - pb.head).normalized()
    print(f"f={FR} {bn}: produced={tuple(round(x,2) for x in produced)}")

# render mesh front + side
mbb = [mesh.matrix_world @ Vector(c) for c in mesh.bound_box]
ctr = sum(mbb, Vector()) / 8.0
size = max((max(v[i] for v in mbb) - min(v[i] for v in mbb)) for i in range(3)) or 1.0
sc = bpy.context.scene
sc.render.engine = 'BLENDER_WORKBENCH'
sc.render.resolution_x = 300; sc.render.resolution_y = 460
world = bpy.data.worlds.new("w"); world.color = (0.85, 0.85, 0.88); sc.world = world
ld = bpy.data.lights.new("s", 'SUN'); ld.energy = 4.0
lo = bpy.data.objects.new("s", ld); bpy.context.collection.objects.link(lo)
lo.rotation_euler = (math.radians(55), 0, math.radians(40))

def shot(path, offset, euler):
    for o in [x for x in sc.objects if x.type == 'CAMERA']:
        bpy.data.objects.remove(o, do_unlink=True)
    cd = bpy.data.cameras.new("c"); c = bpy.data.objects.new("c", cd)
    bpy.context.collection.objects.link(c); c.location = ctr + offset
    c.rotation_euler = euler
    sc.camera = c; sc.render.filepath = path; bpy.ops.render.render(write_still=True)

# explicit front (look +Y, up +Z) and side (look -X, up +Z) for a Z-up scene
shot("/tmp/sj_front.png", Vector((0, -size * 2.8, 0)), (math.radians(90), 0, 0))
shot("/tmp/sj_side.png",  Vector((size * 2.8, 0, 0)), (math.radians(90), 0, math.radians(90)))
subprocess.run(["ffmpeg", "-y", "-i", "/tmp/sj_front.png", "-i", "/tmp/sj_side.png",
                "-filter_complex", "hstack", OUT], check=True)
print("RENDERED", OUT)
