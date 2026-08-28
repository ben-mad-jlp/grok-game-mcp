"""Render an animated GLB's ARMATURE as sticks (mesh hidden), front + side, one frame.
NOTE: workbench does NOT render armature sticks (bones aren't render geometry) -> blank image.
Use dump_pose.py + matplotlib (TRELLIS venv has mpl) for a real skeleton plot instead.
Run in UniRig/bpy venv:  python render_skel.py <anim.glb> <out.png> [frame]
"""
import sys, math, bpy
from mathutils import Vector

_args = sys.argv
GLB, OUT = _args[-3], _args[-2] if _args[-1].isdigit() else _args[-1]
FR = int(sys.argv[-1]) if sys.argv[-1].isdigit() else 0
if not sys.argv[-1].isdigit():
    GLB, OUT = sys.argv[-2], sys.argv[-1]

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=GLB)
arm = next(o for o in bpy.context.scene.objects if o.type == 'ARMATURE')
for o in bpy.context.scene.objects:
    if o.type == 'MESH':
        o.hide_render = True
arm.data.display_type = 'STICK'; arm.show_in_front = True
bpy.context.scene.frame_set(FR)
bpy.context.view_layer.update()

# center from posed bone heads
pts = [arm.matrix_world @ pb.head for pb in arm.pose.bones]
ctr = sum(pts, Vector()) / len(pts)
size = max((max(p[i] for p in pts) - min(p[i] for p in pts)) for i in range(3)) or 1.0

sc = bpy.context.scene
sc.render.engine = 'BLENDER_WORKBENCH'
sc.display.shading.show_object_outline = False
sc.render.resolution_x = 300; sc.render.resolution_y = 460
world = bpy.data.worlds.new("w"); world.color = (1, 1, 1); sc.world = world

def shot(path, offset):
    for o in list(bpy.context.scene.objects):
        if o.type == 'CAMERA':
            bpy.data.objects.remove(o, do_unlink=True)
    cam_data = bpy.data.cameras.new("c"); cam = bpy.data.objects.new("c", cam_data)
    bpy.context.collection.objects.link(cam)
    cam.location = ctr + offset
    trk = cam.constraints.new('TRACK_TO'); trk.track_axis = 'TRACK_NEGATIVE_Z'; trk.up_axis = 'UP_Y'
    e = bpy.data.objects.new("e", None); bpy.context.collection.objects.link(e); e.location = ctr
    trk.target = e
    sc.camera = cam
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)

shot("/tmp/skel_front.png", Vector((0, -size * 3, 0)))
shot("/tmp/skel_side.png",  Vector((size * 3, 0, 0)))
# stitch
import subprocess
subprocess.run(["ffmpeg", "-y", "-i", "/tmp/skel_front.png", "-i", "/tmp/skel_side.png",
                "-filter_complex", "hstack", OUT], check=True)
print("SKEL", OUT, "frame", FR)
