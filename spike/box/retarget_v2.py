"""Retarget SMPL motion onto an EXISTING rigged character (rotation-only, world-delta).

Unlike retarget.py (which built a new SMPL armature, re-skinned, and direction-FK'd — and
collapsed the mesh), this keeps the character's UniRig armature + skin weights UNTOUCHED and
only writes per-bone rotations sourced from SMPL's own local rotation matrices.

Run in the UniRig/bpy venv:
  python retarget_v2.py <rigged_char.glb> <walk_smpl.npz> <walk_retarget.json> <out.glb>

Math (per mapped SMPL joint s -> target bone t, per frame):
  Rs_world      = forward-accumulate SMPL local matrices down the parent chain   (SMPL frame)
  Rs_world_bl   = CONV · Rs_world · CONV^-1                                       (-> Blender frame)
  Rt_world      = Rs_world_bl · Rt_rest_world(t)                                  (apply to target rest)
  pose: pb.matrix = Translation(pb.head_posed) · Rt_world                         (rotation only; head from parent)
SMPL rest pose is the canonical zero-pose, so Rs_rest_world == identity and drops out.

STATUS (2026-06-19): RETARGET MATH IS SOUND — root cause is SKIN WEIGHTS, not the transform.
- Bisection: FK of npz rotations reproduces known-good joint positions (err ~0.005) -> rotations
  read correctly. Single-joint test: driven bones track the human (arm down @f0, forward @f72).
- Frame/camera conventions nailed: CONV=-90degX; render with EXPLICIT z-up cameras
  (rotation_euler=(90,0,0) front; (90,0,90) side). The earlier "arms = horizontal wings" was a
  rolled camera (TRACK_TO up_axis=UP_Y on a z-up scene) + bad weights, NOT a retarget error.
- ROOT CAUSE: UniRig auto-weights deform badly under large limb rotation. bone_7 (upper arm,
  sits z~0.43) carries mass=885 with centroid z=0.20 -> it over-controls a low torso swath, so
  rotating it correctly still smears the body. Weights were only ever validated for the STATIC
  rigged pose, not animation.
- NEXT (weights, not math): (1) clean/limit bone-heat weights, or (2) re-skin to SMPL skeleton
  (design fallback #3), or (3) validate pipeline on a cleaner rig (nepobaby/Mixamo) first.
"""
import sys, json, math
import numpy as np
import bpy
from mathutils import Vector, Matrix

import os
CHAR, NPZ, JSON_, OUT = sys.argv[-4], sys.argv[-3], sys.argv[-2], sys.argv[-1]
SKIP_ROOT_ROT = os.environ.get("SKIP_ROOT_ROT") == "1"  # pin root rotation at rest (isolate global_orient)
ZERO_GLOBAL = os.environ.get("ZERO_GLOBAL") == "1"      # drop global_orient (camera tilt) -> face-forward walk

# --- frame correction: SMPL is y-up, Blender is z-up. glTF import converts the armature to z-up,
#     so SMPL world rotations must be conjugated into Blender's frame. Flip CONV_DEG sign / axis
#     here if the first render shows the body lying down or facing backwards. -----------------
# Frame conversion -> Blender z-up. With global_orient (camera frame, y-DOWN) use -90.
# With ZERO_GLOBAL (SMPL canonical frame, y-UP) use +90. Override via CONV_DEG.
_conv_deg = float(os.environ.get("CONV_DEG", "-90"))
CONV = Matrix.Rotation(math.radians(_conv_deg), 3, 'X')

# --- SMPL(24, standard order) -> UniRig bone name. Fingers (bone_10..24, 29..43) left at rest.
#     SMPL hands (22,23) dropped. See design-retarget-smpl-to-unirig. -------------------------
SMPL2BONE = {
    0: "bone_0",                       # pelvis
    1: "bone_44", 2: "bone_48",        # L/R hip
    3: "bone_1",                       # spine1
    4: "bone_45", 5: "bone_49",        # L/R knee
    6: "bone_2",                       # spine2
    7: "bone_46", 8: "bone_50",        # L/R ankle
    9: "bone_3",                       # spine3
    10: "bone_47", 11: "bone_51",      # L/R foot
    12: "bone_4",                      # neck
    # 13/14 (L/R collar) intentionally UNMAPPED — UniRig clavicle rest axis differs wildly from
    # SMPL's, so driving it over-rotates the shoulders into wings. Collar barely moves in a walk;
    # leaving bone_6/25 at rest keeps the shoulders planted. Arm hangs from shoulder (bone_7/26).
    15: "bone_5",                      # head
    16: "bone_7", 17: "bone_26",       # L/R shoulder
    18: "bone_8", 19: "bone_27",       # L/R elbow
    20: "bone_9", 21: "bone_28",       # L/R wrist
}

# ----------------------------------------------------------------------------------------------
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=CHAR)
arm = next(o for o in bpy.context.scene.objects if o.type == 'ARMATURE')
bpy.context.view_layer.objects.active = arm
for pb in arm.pose.bones:
    pb.rotation_mode = 'QUATERNION'

# target rest world rotation per bone (armature world transform folded in, scale removed)
bpy.context.view_layer.update()
RT_REST = {}
for b in arm.data.bones:
    m = (arm.matrix_world @ b.matrix_local).to_3x3()
    m.normalize()                       # drop any uniform scale -> pure rotation
    RT_REST[b.name] = m

# --- SMPL motion ------------------------------------------------------------------------------
D = json.load(open(JSON_))
PAR = D["parents"]                      # 24, root = -1
REST = [Vector(p) for p in D["rest"]]
MOT = D["motion"]                       # (F, 24, 3) positions, for the root track
z = np.load(NPZ)
go = z["global_orient"]                 # (F,1,3,3)
bp = z["body_pose"]                     # (F,23,3,3)
F = go.shape[0]
NJ = 24

def smpl_local(f):
    """24 local rotation matrices for frame f (idx0 = global_orient, 1..23 = body_pose)."""
    root = Matrix.Identity(3) if ZERO_GLOBAL else Matrix(go[f, 0].tolist())
    out = [root]
    for i in range(23):
        out.append(Matrix(bp[f, i].tolist()))
    return out

# height ratio for root translation (SMPL rest extent vs char rest extent, along up axis)
ry = [p.y for p in REST]
smpl_h = max(ry) - min(ry)
bb = [arm.matrix_world @ Vector(c) for c in arm.bound_box] if arm.bound_box else None
mesh = next((o for o in bpy.context.scene.objects if o.type == 'MESH'), None)
mbb = [mesh.matrix_world @ Vector(c) for c in mesh.bound_box]
char_h = max(v.z for v in mbb) - min(v.z for v in mbb)   # Blender z-up after import
HSCALE = char_h / smpl_h if smpl_h > 1e-6 else 1.0
print(f"smpl_h={smpl_h:.3f} char_h={char_h:.3f} HSCALE={HSCALE:.3f}")

# target bones in hierarchy order (parent before child) so pb.head reflects posed parent
def depth(b):
    d = 0
    while b.parent:
        b = b.parent; d += 1
    return d
ORDER = sorted((b.name for b in arm.data.bones), key=lambda n: depth(arm.data.bones[n]))

scene = bpy.context.scene
scene.frame_start = 0
scene.frame_end = F - 1
pelvis_rest = REST[0]

for f in range(F):
    scene.frame_set(f)
    L = smpl_local(f)
    # SMPL world rotations (forward accumulate)
    W = [None] * NJ
    for j in range(NJ):
        W[j] = L[j] if PAR[j] < 0 else (W[PAR[j]] @ L[j])
    # Blender-frame source rotations
    Wbl = {j: (CONV @ W[j] @ CONV.transposed()) for j in range(NJ)}

    for bname in ORDER:
        s = next((k for k, v in SMPL2BONE.items() if v == bname), None)
        if s is None:
            continue
        if SKIP_ROOT_ROT and s == 0:   # leave pelvis rotation at rest, drive everything else
            continue
        pb = arm.pose.bones[bname]
        Rt_world = Wbl[s] @ RT_REST[bname]
        bpy.context.view_layer.update()
        head = pb.head.copy()
        pb.matrix = Matrix.Translation(head) @ Rt_world.to_4x4()
        bpy.context.view_layer.update()

    # root translation track (pelvis displacement, SMPL->Blender, scaled)
    root = arm.pose.bones[SMPL2BONE[0]]
    disp = (Vector(MOT[f][0]) - pelvis_rest) * HSCALE
    disp_bl = CONV @ disp
    bpy.context.view_layer.update()
    root.matrix = Matrix.Translation(arm.pose.bones[SMPL2BONE[0]].head + disp_bl) @ root.matrix.to_3x3().to_4x4()

    for pb in arm.pose.bones:
        pb.keyframe_insert(data_path="rotation_quaternion", frame=f)
    root.keyframe_insert(data_path="location", frame=f)

    if f in (0, 72, 120):
        bpy.context.view_layer.update()
        ua = arm.pose.bones["bone_7"]           # L upper arm
        vdir = (ua.tail - ua.head).normalized()  # produced world dir
        # expected: SMPL L-shoulder->elbow dir (camera frame) conjugated to Blender
        sdir_cam = (Vector(MOT[f][18]) - Vector(MOT[f][16])).normalized()
        exp = (CONV @ sdir_cam)
        print(f"DBG f={f} bone_7 produced={tuple(round(x,2) for x in vdir)} expected={tuple(round(x,2) for x in exp)}")

if mesh:
    mesh.data.validate()
bpy.ops.object.select_all(action='SELECT')
bpy.ops.export_scene.gltf(filepath=OUT, export_format='GLB',
                          export_skins=True, export_animations=True)
print("EXPORTED", OUT, "frames", F)
