"""Re-render the cached Tripo head at 4 yaw values with a fixed camera (works for any model axis)."""
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
import bpy
from mathutils import Vector

OUT = Path(sys.argv[sys.argv.index('--') + 1]).resolve()
BLEND = OUT / 'tripo_head.blend'

bpy.ops.wm.open_mainfile(filepath=str(BLEND))
bpy.context.view_layer.update()
meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
root = bpy.data.objects.new('YawRoot', None)
bpy.context.scene.collection.objects.link(root)
for o in meshes:
    o.parent = root

lo = Vector((1e9,) * 3)
hi = Vector((-1e9,) * 3)
for o in meshes:
    for c in o.bound_box:
        w = o.matrix_world @ Vector(c)
        for i in range(3):
            lo[i] = min(lo[i], w[i])
            hi[i] = max(hi[i], w[i])
center = (lo + hi) / 2
radius = max((hi - lo).length / 2, 0.5)

scene = bpy.context.scene
scene.render.resolution_x = 540
scene.render.resolution_y = 810

# the cached .blend was saved before the studio rig existed -> build it here
if scene.world is None:
    scene.world = bpy.data.worlds.new('W')
scene.world.use_nodes = True
bg = scene.world.node_tree.nodes['Background']
bg.inputs[0].default_value = (0.05, 0.05, 0.06, 1)
bg.inputs[1].default_value = 1.0
for name, loc, energy in (('key', (2.2, -3.0, 3.0), 900), ('fill', (-3.0, -1.5, 1.2), 300), ('rim', (0, 3.0, 2.5), 500)):
    if name in bpy.data.objects:
        continue
    ld = bpy.data.lights.new(name, 'AREA')
    ld.energy = energy
    ld.size = 3.0
    lo_ = bpy.data.objects.new(name, ld)
    lo_.location = Vector(loc) * max(radius, 1.0) * 0.9 + center
    lo_.rotation_euler = (center - lo_.location).to_track_quat('-Z', 'Y').to_euler()
    scene.collection.objects.link(lo_)
cam = scene.camera
if cam is None:
    cam_data = bpy.data.cameras.new('Cam')
    cam = bpy.data.objects.new('Cam', cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
cam.data.lens = 70
dist = radius * 3.2
for yaw_deg in (0, 90, 180, 270):
    root.rotation_euler = (0, 0, math.radians(yaw_deg))
    bpy.context.view_layer.update()
    cam.location = center + Vector((0, -dist, 0))
    cam.rotation_euler = (center - cam.location).to_track_quat('-Z', 'Y').to_euler()
    scene.render.filepath = str(OUT / f'yaw_{yaw_deg:03d}.png')
    bpy.ops.render.render(write_still=True)
    print('YAW_OK', yaw_deg)
