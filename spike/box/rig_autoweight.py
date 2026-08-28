"""Finish a rig with Blender automatic weights: UniRig skeleton + mesh -> rigged GLB.
  .venv/bin/python rig_autoweight.py <mesh.glb> <skeleton.fbx> <out_rigged.glb>
"""
import bpy, sys

mesh_path, skel_path, out_path = sys.argv[-3], sys.argv[-2], sys.argv[-1]
bpy.ops.wm.read_factory_settings(use_empty=True)

bpy.ops.import_scene.gltf(filepath=mesh_path)
meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
m = meshes[0]
print(f"mesh verts={len(m.data.vertices)} uv_layers={[u.name for u in m.data.uv_layers]} "
      f"materials={[mat.name for mat in m.data.materials]}", flush=True)

good_meshes = set(meshes)
bpy.ops.import_scene.fbx(filepath=skel_path)
arm = [o for o in bpy.context.scene.objects if o.type == 'ARMATURE'][0]
# the skeleton FBX bundles its own bare extracted mesh — delete it so only the textured mesh exports
junk = [o for o in bpy.context.scene.objects if o.type == 'MESH' and o not in good_meshes]
print(f"deleting {len(junk)} bundled skeleton mesh(es)", flush=True)
for o in junk:
    bpy.data.objects.remove(o, do_unlink=True)
deform_bones = [b.name for b in arm.data.bones if b.use_deform]
print(f"armature bones={len(arm.data.bones)} deform={len(deform_bones)}", flush=True)

# bone-heat needs a clean manifold-ish mesh — TRELLIS marching-cubes meshes have duplicate
# verts / inconsistent normals that make the heat solve silently produce 0 weights. Clean first.
bpy.ops.object.select_all(action='DESELECT')
bpy.context.view_layer.objects.active = m; m.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='SELECT')
bpy.ops.mesh.remove_doubles(threshold=1e-4)
bpy.ops.mesh.normals_make_consistent(inside=False)
bpy.ops.mesh.delete_loose()
bpy.ops.object.mode_set(mode='OBJECT')
m.data.validate(verbose=False)

bpy.ops.object.select_all(action='DESELECT')
for me in meshes:
    me.select_set(True)
bpy.context.view_layer.objects.active = arm
arm.select_set(True)
bpy.ops.object.parent_set(type='ARMATURE_AUTO')   # bone-heat (warns, never raises, on failure)
method = "bone-heat"

weighted = sum(1 for v in m.data.vertices if len(v.groups) > 0)
if weighted == 0:
    # bone-heat failed → guaranteed rigid fallback: weight each vertex 1.0 to its nearest bone.
    import mathutils
    method = "nearest-bone-fallback"
    groups = {b.name: (m.vertex_groups.get(b.name) or m.vertex_groups.new(name=b.name)) for b in arm.data.bones}
    bone_centers = [(b.name, arm.matrix_world @ ((b.head_local + b.tail_local) / 2)) for b in arm.data.bones]
    mw = m.matrix_world
    for v in m.data.vertices:
        p = mw @ v.co
        nb = min(bone_centers, key=lambda bc: (bc[1] - p).length)[0]
        groups[nb].add([v.index], 1.0, 'REPLACE')
    weighted = sum(1 for v in m.data.vertices if len(v.groups) > 0)

vg = len(m.vertex_groups)
print(f"method={method} vertex_groups={vg} weighted_verts={weighted}/{len(m.data.vertices)}", flush=True)
has_mod = any(mod.type == 'ARMATURE' for mod in m.modifiers)
print(f"armature_modifier_present={has_mod}", flush=True)

# TRELLIS meshes are slightly non-manifold -> the glTF exporter flags them invalid and drops
# JOINTS_0/WEIGHTS_0/TEXCOORD_0. Validate/clean the mesh data so skinning + UVs survive export.
removed = m.data.validate(verbose=False)
m.data.update()
print(f"mesh validated (had_errors={removed})", flush=True)

bpy.ops.object.select_all(action='SELECT')
# FBX: robust skin-weight export (canonical rigged-character format)
fbx_path = out_path.rsplit('.', 1)[0] + '.fbx'
bpy.ops.export_scene.fbx(filepath=fbx_path, add_leaf_bones=False, bake_anim=False,
                         use_selection=False, path_mode='COPY', embed_textures=True)
print("EXPORTED_FBX", fbx_path, flush=True)
# GLB too — triangulate the mesh DATA (not via apply, which would bake the armature) so the
# exporter stops flagging it invalid and keeps skin + UV.
for me in meshes:
    bpy.ops.object.select_all(action='DESELECT')
    bpy.context.view_layer.objects.active = me; me.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.mesh.quads_convert_to_tris()
    bpy.ops.mesh.delete_loose()
    bpy.ops.object.mode_set(mode='OBJECT')
    me.data.validate(verbose=False)
bpy.ops.object.select_all(action='SELECT')
bpy.ops.export_scene.gltf(filepath=out_path, export_format='GLB',
                          export_skins=True, export_animations=False)
print("EXPORTED_GLB", out_path, flush=True)
