"""Render a static (non-animated) GLB from 3 angles (front, 3/4, side) -> one stitched PNG.
For judging depth-relief meshes: oblique angles reveal the displacement that a front view hides.
Run in UniRig/bpy venv:  python render_static.py <model.glb> <out.png>
"""
import sys, math, subprocess
import bpy
from mathutils import Vector

GLB, OUT = sys.argv[-2], sys.argv[-1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=GLB)
mesh = next(o for o in bpy.context.scene.objects if o.type == 'MESH')
bpy.context.view_layer.update()

bb = [mesh.matrix_world @ Vector(c) for c in mesh.bound_box]
ctr = sum(bb, Vector()) / 8.0
size = max((max(v[i] for v in bb) - min(v[i] for v in bb)) for i in range(3)) or 1.0

sc = bpy.context.scene
sc.render.engine = 'BLENDER_WORKBENCH'
sc.render.resolution_x = 380; sc.render.resolution_y = 380
# show the projected texture (workbench defaults to flat grey 'OBJECT' color)
sc.display.shading.color_type = 'TEXTURE'
world = bpy.data.worlds.new("w"); world.color = (0.85, 0.85, 0.88); sc.world = world
ld = bpy.data.lights.new("s", 'SUN'); ld.energy = 3.0
lo = bpy.data.objects.new("s", ld); bpy.context.collection.objects.link(lo)
lo.rotation_euler = (math.radians(50), 0, math.radians(40))

def shot(path, loc, euler):
    for o in [x for x in sc.objects if x.type == 'CAMERA']:
        bpy.data.objects.remove(o, do_unlink=True)
    cd = bpy.data.cameras.new("c"); c = bpy.data.objects.new("c", cd)
    bpy.context.collection.objects.link(c)
    c.location = ctr + loc; c.rotation_euler = euler
    sc.camera = c; sc.render.filepath = path; bpy.ops.render.render(write_still=True)

d = size * 2.2
# front (look +Y), 3/4 (look from -Y+X up a bit), side (look -X)
shot("/tmp/s_front.png", Vector((0, -d, 0)),            (math.radians(90), 0, 0))
shot("/tmp/s_34.png",    Vector((d*0.7, -d*0.7, d*0.5)), (math.radians(60), 0, math.radians(45)))
shot("/tmp/s_side.png",  Vector((d, 0, 0)),              (math.radians(90), 0, math.radians(90)))
subprocess.run(["ffmpeg", "-y", "-i", "/tmp/s_front.png", "-i", "/tmp/s_34.png", "-i", "/tmp/s_side.png",
                "-filter_complex", "hstack=inputs=3", OUT], check=True)
print("STATIC", OUT)
