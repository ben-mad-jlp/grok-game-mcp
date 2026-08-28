"""Retarget SMPL motion onto a character mesh (position-direction FK) → animated GLB.
Builds a SMPL-topology armature fit to the mesh, skins (bone-heat), drives bones by per-frame
joint directions. Run in UniRig venv (bpy). Usage:
  python retarget.py <char.glb> <walk_retarget.json> <out.glb>
"""
import sys, json, bpy
from mathutils import Vector, Matrix

char, motion_json, out = sys.argv[-3], sys.argv[-2], sys.argv[-1]
D = json.load(open(motion_json))
PAR = D["parents"]; REST = [Vector(p) for p in D["rest"]]; MOT = D["motion"]
# primary child per joint (for bone tail / direction); -1 = leaf
CHILD = [3,4,5,6,7,8,9,10,11,12,-1,-1,15,16,17,-1,18,19,20,21,22,23,-1,-1]
NJ = 24

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=char)
mesh = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
# character bbox (assume Y up)
bb = [mesh.matrix_world @ Vector(c) for c in mesh.bound_box]
cy = [v.y for v in bb]; cx=[v.x for v in bb]; cz=[v.z for v in bb]
char_h = max(cy)-min(cy); char_footy = min(cy); char_cx=(max(cx)+min(cx))/2; char_cz=(max(cz)+min(cz))/2

# fit SMPL rest (y up) to character: scale by height, drop feet to char feet, center x/z
ry = [p.y for p in REST]; smpl_h = max(ry)-min(ry); s = char_h/smpl_h
def fit(p):  # SMPL space -> blender world
    return Vector(((p[0])*s + char_cx, (p[1]-min(ry))*s + char_footy, (p[2])*s + char_cz))
RESTW = [fit(p) for p in REST]

# build armature
arm_data = bpy.data.armatures.new("smpl"); arm = bpy.data.objects.new("smpl", arm_data)
bpy.context.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
ebs=[]
for j in range(NJ):
    b = arm_data.edit_bones.new(f"j{j}")
    head = RESTW[j]
    if CHILD[j] >= 0: tail = RESTW[CHILD[j]]
    else:  # leaf: extend along parent dir
        pj = PAR[j]; d = (RESTW[j]-RESTW[pj]).normalized() if pj>=0 else Vector((0,0.1,0))
        tail = head + d*max(char_h*0.05, 1e-3)
    if (tail-head).length < 1e-4: tail = head + Vector((0,1e-3,0))
    b.head=head; b.tail=tail; ebs.append(b)
for j in range(NJ):
    if PAR[j] >= 0: ebs[j].parent = ebs[PAR[j]]
bpy.ops.object.mode_set(mode='OBJECT')

# clean mesh + skin (bone-heat, with nearest-bone fallback)
bpy.ops.object.select_all(action='DESELECT'); bpy.context.view_layer.objects.active=mesh; mesh.select_set(True)
bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT')
bpy.ops.mesh.remove_doubles(threshold=1e-4); bpy.ops.mesh.normals_make_consistent(inside=False)
bpy.ops.object.mode_set(mode='OBJECT'); mesh.data.validate()
bpy.ops.object.select_all(action='DESELECT'); mesh.select_set(True); arm.select_set(True)
bpy.context.view_layer.objects.active=arm
bpy.ops.object.parent_set(type='ARMATURE_AUTO')
if sum(1 for v in mesh.data.vertices if len(v.groups))==0:
    groups={b.name:(mesh.vertex_groups.get(b.name) or mesh.vertex_groups.new(name=b.name)) for b in arm.data.bones}
    centers=[(b.name,(arm.matrix_world@((b.head_local+b.tail_local)/2))) for b in arm.data.bones]
    for v in mesh.data.vertices:
        p=mesh.matrix_world@v.co; nb=min(centers,key=lambda c:(c[1]-p).length)[0]; groups[nb].add([v.index],1.0,'REPLACE')

# animate: per frame set each bone world rotation from joint direction (parent-first)
arm.rotation_mode='QUATERNION'
for pb in arm.pose.bones: pb.rotation_mode='QUATERNION'
order=[j for j in range(NJ)]  # already root-first (parents < children in SMPL)
scene=bpy.context.scene; scene.frame_start=0; scene.frame_end=len(MOT)-1
for f,frame in enumerate(MOT):
    scene.frame_set(f)
    JW=[fit(p) for p in frame]
    for j in order:
        if CHILD[j] < 0: continue
        pb=arm.pose.bones[f"j{j}"]
        d=(JW[CHILD[j]]-JW[j]).normalized()
        bpy.context.view_layer.update()
        head=pb.head.copy()
        quat=d.to_track_quat('Y','Z')
        pb.matrix=Matrix.Translation(head)@quat.to_matrix().to_4x4()
        bpy.context.view_layer.update()
    for pb in arm.pose.bones:
        pb.keyframe_insert(data_path="rotation_quaternion", frame=f)

mesh.data.validate()
bpy.ops.object.select_all(action='SELECT')
bpy.ops.export_scene.gltf(filepath=out, export_format='GLB', export_skins=True, export_animations=True)
print("EXPORTED", out, "frames", len(MOT))
