"""Load an animated skinned GLB, dump per-frame deformed vertices + faces → npz (bpy)."""
import sys, bpy, numpy as np
glb, out = sys.argv[-2], sys.argv[-1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
mesh = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
sc = bpy.context.scene
# faces (triangulate the base)
deps = bpy.context.evaluated_depsgraph_get()
me0 = mesh.evaluated_get(deps).to_mesh()
me0.calc_loop_triangles()
faces = np.array([[t.vertices[0], t.vertices[1], t.vertices[2]] for t in me0.loop_triangles], dtype=np.int32)
seq = []
for f in range(sc.frame_start, sc.frame_end + 1):
    sc.frame_set(f)
    deps = bpy.context.evaluated_depsgraph_get()
    ob = mesh.evaluated_get(deps); m = ob.to_mesh()
    V = np.array([(mesh.matrix_world @ v.co)[:] for v in m.vertices], dtype=np.float32)
    seq.append(V); ob.to_mesh_clear()
np.savez(out, verts=np.array(seq), faces=faces)
print("dumped", len(seq), "frames", seq[0].shape, "faces", faces.shape, "->", out)
