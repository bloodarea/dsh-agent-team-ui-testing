"""V9 R8: neutral clay verification render of the rebuilt R7 realistic merged file."""
import argparse
from pathlib import Path
import sys
import bpy
import numpy as np
from mathutils import Vector

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True)
ap.add_argument("--views", default="front")
ap.add_argument("--samples", type=int, default=8)
args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
scene = bpy.context.scene
obj = next(o for o in bpy.data.objects if o.type == "MESH")
me = obj.data
# Single clay material replacing both source texture slots.
mat = bpy.data.materials.new("R8RebuildClay"); mat.use_nodes = True
bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
bsdf.inputs["Base Color"].default_value = (0.52, 0.54, 0.57, 1.0)
bsdf.inputs["Roughness"].default_value = 0.62
for i in range(len(me.materials)):
    me.materials[i] = mat
for p in me.polygons:
    p.use_smooth = True
c = np.array([-0.005, 0.0, 0.0438]); span_z = 0.902; span_y = 0.338
scene.render.engine = "CYCLES"; scene.cycles.device = "CPU"; scene.cycles.samples = args.samples
scene.cycles.use_denoising = True
scene.render.resolution_x, scene.render.resolution_y = 900, 1100
scene.render.image_settings.file_format = "PNG"; scene.render.image_settings.color_mode = "RGB"
scene.view_settings.view_transform = "AgX"
world = bpy.data.worlds[0] if bpy.data.worlds else bpy.data.worlds.new("W")
scene.world = world; world.use_nodes = True
bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None) or world.node_tree.nodes.new("ShaderNodeBackground")
bg.inputs[0].default_value = (0.055, 0.065, 0.08, 1.0); bg.inputs[1].default_value = 0.55

def look_at(o, target):
    o.rotation_euler = (Vector(target) - o.location).to_track_quat("-Z", "Y").to_euler()

def add_area(name, loc, target, power, size, color):
    d = bpy.data.lights.new(name, "AREA"); d.energy = power; d.shape = "DISK"; d.size = size; d.color = color
    o = bpy.data.objects.new(name, d); scene.collection.objects.link(o)
    o.location = loc; look_at(o, target)

r = span_z
add_area("key", (c[0]+1.8*r, c[1]+1.0*r, c[2]+1.7*r), c, 150*r*r, 1.9*r, (1.0,0.97,0.93))
add_area("fill", (c[0]+1.8*r, c[1]-1.4*r, c[2]+0.8*r), c, 75*r*r, 2.2*r, (0.88,0.92,1.0))
add_area("rim", (c[0]-1.5*r, c[1]+0.2*r, c[2]+1.4*r), c, 95*r*r, 1.8*r, (0.95,0.97,1.0))
cd = bpy.data.cameras.new("Cam"); cd.type = "ORTHO"; cam = bpy.data.objects.new("Cam", cd)
scene.collection.objects.link(cam); scene.camera = cam
scale = max(span_z*1.04/(1100/900), span_y*1.12)
views = {"front": c+np.array([3.0,0,0]), "three_quarter": c+np.array([2.2,1.7,0.18]), "side": c+np.array([0,-3.0,0]), "back": c+np.array([-3.0,0,0])}
for name in args.views.split(","):
    cam.location = views[name]; look_at(cam, c); cd.ortho_scale = float(scale if name != "three_quarter" else scale*1.06)
    scene.render.filepath = str(out / f"rebuilt_real_{name}.png")
    bpy.ops.render.render(write_still=True)
    print("REBUILT_REAL_RENDERED", name, flush=True)
