"""Re-skin a rigged GLB with cleaner bone-heat weights (the UniRig auto-weights over-control:
one arm bone carried a huge low-centroid mass and smeared the torso under animation).
Clears existing weights, recomputes ARMATURE_AUTO (bone heat), Limit Total=4, normalize, smooth.
Run in UniRig/bpy venv:  python reskin.py <rigged.glb> <out.glb>
"""
import sys, bpy
GLB, OUT = sys.argv[-2], sys.argv[-1]

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=GLB)
arm = next(o for o in bpy.context.scene.objects if o.type == 'ARMATURE')
mesh = next(o for o in bpy.context.scene.objects if o.type == 'MESH')

# clear the existing (bad) weights + any armature-parent relationship
bpy.ops.object.select_all(action='DESELECT')
bpy.context.view_layer.objects.active = mesh; mesh.select_set(True)
mesh.vertex_groups.clear()
# drop existing armature modifiers so parent_set re-adds a single clean one
for m in list(mesh.modifiers):
    if m.type == 'ARMATURE':
        mesh.modifiers.remove(m)

# light mesh cleanup before heat (matches rig_model lessons: doubles + consistent normals)
bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT')
bpy.ops.mesh.remove_doubles(threshold=1e-4)
bpy.ops.mesh.normals_make_consistent(inside=False)
bpy.ops.object.mode_set(mode='OBJECT'); mesh.data.validate()

# recompute bone-heat weights
bpy.ops.object.select_all(action='DESELECT')
mesh.select_set(True); arm.select_set(True); bpy.context.view_layer.objects.active = arm
bpy.ops.object.parent_set(type='ARMATURE_AUTO')

# clean weights: cap influences, normalize, smooth (kills the torso bleed)
bpy.ops.object.select_all(action='DESELECT')
bpy.context.view_layer.objects.active = mesh; mesh.select_set(True)
bpy.ops.object.vertex_group_limit_total(limit=4)
bpy.ops.object.vertex_group_normalize_all(lock_active=False)
bpy.ops.object.mode_set(mode='WEIGHT_PAINT')
bpy.ops.object.vertex_group_smooth(factor=0.5, repeat=3, expand=0.0)
bpy.ops.object.mode_set(mode='OBJECT')
bpy.ops.object.vertex_group_normalize_all(lock_active=False)

mesh.data.validate()
bpy.ops.object.select_all(action='SELECT')
bpy.ops.export_scene.gltf(filepath=OUT, export_format='GLB', export_skins=True)
print("RESKINNED", OUT)
