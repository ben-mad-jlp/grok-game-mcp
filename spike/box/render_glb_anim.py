"""Render an animated (skinned) GLB to mp4 via Blender workbench, headless.
Run in the UniRig/bpy venv:  python render_glb_anim.py <anim.glb> <out.mp4> [step]
"""
import sys, bpy
from mathutils import Vector

GLB, OUT = sys.argv[-3], sys.argv[-2] if len(sys.argv) >= 4 and sys.argv[-1].isdigit() else sys.argv[-1]
if len(sys.argv) >= 4 and sys.argv[-1].isdigit():
    GLB, OUT, STEP = sys.argv[-3], sys.argv[-2], int(sys.argv[-1])
else:
    GLB, OUT, STEP = sys.argv[-2], sys.argv[-1], 1

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=GLB)
mesh = next(o for o in bpy.context.scene.objects if o.type == 'MESH')

# bbox center / size in world (frame 0)
bb = [mesh.matrix_world @ Vector(c) for c in mesh.bound_box]
ctr = sum(bb, Vector()) / 8.0
size = max((max(v[i] for v in bb) - min(v[i] for v in bb)) for i in range(3))

import math
# explicit FRONT camera for a Z-up scene: look along +Y, up = +Z (rotation_euler X=90deg).
# No TRACK_TO (its up_axis kept rolling the frame). Arms hanging -Z must read as VERTICAL.
cam_data = bpy.data.cameras.new("cam"); cam = bpy.data.objects.new("cam", cam_data)
bpy.context.collection.objects.link(cam)
cam.location = ctr + Vector((0, -size * 2.8, 0))
cam.rotation_euler = (math.radians(90), 0, 0)
bpy.context.scene.camera = cam

# light + non-black world
light_data = bpy.data.lights.new("sun", 'SUN'); light_data.energy = 4.0
light = bpy.data.objects.new("sun", light_data); bpy.context.collection.objects.link(light)
light.rotation_euler = (math.radians(55), 0, math.radians(40))
world = bpy.data.worlds.new("w"); world.color = (0.85, 0.85, 0.88)
bpy.context.scene.world = world

sc = bpy.context.scene
sc.render.engine = 'BLENDER_WORKBENCH'
sc.render.resolution_x = 360; sc.render.resolution_y = 480
sc.render.fps = 24
sc.frame_step = STEP
sc.render.image_settings.file_format = 'FFMPEG'
sc.render.ffmpeg.format = 'MPEG4'; sc.render.ffmpeg.codec = 'H264'
sc.render.filepath = OUT
bpy.ops.render.render(animation=True)
print("RENDERED", OUT)
