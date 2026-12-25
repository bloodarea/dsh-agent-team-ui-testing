"""Advisor-requested three-way check on original anime merged: original clay,
faces proposed for deletion marked bright green, and (separately) deleted."""
import argparse
from pathlib import Path
import sys
import bpy
import numpy as np
from mathutils import Vector

ap = argparse.ArgumentParser()
ap.add_argument("--labels", required=True); ap.add_argument("--components", required=True)
ap.add_argument("--out", required=True)
args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
scene = bpy.context.scene; ob = next(o for o in bpy.data.objects if o.type == "MESH"); me = ob.data
nf = len(me.polygons); nv = len(me.vertices)
labels = np.load(args.labels)["labels"]; sc = np.load(args.components)
sel = sc["selectedFaces"]; fr = sc["faceRoots"]; vals, cnts = np.unique(fr, return_counts=True); mainroot = int(vals[np.argmax(cnts)])
fullroot = np.full(nf, -1, dtype=np.int64); fullroot[sel] = fr
co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co); p = co.reshape(-1, 3)
loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
starts = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_start", starts); tris = loops[starts[:, None] + np.arange(3)[None, :]]
cent = p[tris].mean(axis=1)
hide = (fullroot == mainroot) & (cent[:, 2] < 0.31)
print("GREEN_FACES", int(hide.sum()), "of", nf, flush=True)
# clay and green and transparent materials
clay = bpy.data.materials.new("OriginalClay"); clay.use_nodes = True
b = next(n for n in clay.node_tree.nodes if n.type == "BSDF_PRINCIPLED"); b.inputs["Base Color"].default_value = (.52,.54,.57,1); b.inputs["Roughness"].default_value = .62
green = bpy.data.materials.new("MarkedGreen"); green.use_nodes = True
gn = green.node_tree; [gn.nodes.remove(n) for n in list(gn.nodes) if n.type != "OUTPUT_MATERIAL"]
outn = next(n for n in gn.nodes if n.type == "OUTPUT_MATERIAL"); em = gn.nodes.new("ShaderNodeEmission"); em.inputs["Color"].default_value = (0.05, 0.85, 0.12, 1); em.inputs["Strength"].default_value = 1.5; gn.links.new(em.outputs[0], outn.inputs["Surface"])
trans = bpy.data.materials.new("HideTransparent"); trans.use_nodes = True; tn = trans.node_tree; [tn.nodes.remove(n) for n in list(tn.nodes) if n.type != "OUTPUT_MATERIAL"]
tnout = next(n for n in tn.nodes if n.type == "OUTPUT_MATERIAL"); tr = tn.nodes.new("ShaderNodeBsdfTransparent"); tn.links.new(tr.outputs[0], tnout.inputs["Surface"])
while len(me.materials) < 3: me.materials.append(clay)
me.materials[0] = clay; me.materials[1] = clay; me.materials[2] = green
mat0 = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("material_index", mat0)
# render setup
c = np.array([-0.00005, 0.0, -0.0019]); span_z = 0.97718; span_y = 0.4296
scene.render.engine = "CYCLES"; scene.cycles.device = "CPU"; scene.cycles.samples = 8; scene.cycles.use_denoising = True
scene.render.resolution_x, scene.render.resolution_y = 900, 1100; scene.view_settings.view_transform = "AgX"; scene.render.image_settings.file_format = "PNG"
world = bpy.data.worlds[0] if bpy.data.worlds else bpy.data.worlds.new("W"); scene.world = world; world.use_nodes = True
bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None) or world.node_tree.nodes.new("ShaderNodeBackground"); bg.inputs[0].default_value = (.055,.065,.08,1); bg.inputs[1].default_value = .55
def look_at(o, target): o.rotation_euler = (Vector(target) - o.location).to_track_quat("-Z", "Y").to_euler()
def area(name, loc, target, power, size, color):
    d = bpy.data.lights.new(name, "AREA"); d.energy = power; d.shape = "DISK"; d.size = size; d.color = color; o = bpy.data.objects.new(name, d); scene.collection.objects.link(o); o.location = loc; look_at(o, target)
r = span_z
area("key", (c[0]+1.8*r,c[1]+1.0*r,c[2]+1.7*r), c, 150*r*r, 1.9*r, (1,.97,.93)); area("fill", (c[0]+1.8*r,c[1]-1.4*r,c[2]+.8*r), c, 75*r*r, 2.2*r, (.88,.92,1)); area("rim", (c[0]-1.5*r,c[1]+.2*r,c[2]+1.4*r), c, 95*r*r, 1.8*r, (.95,.97,1))
cd = bpy.data.cameras.new("Cam"); cd.type = "ORTHO"; cam = bpy.data.objects.new("Cam", cd); scene.collection.objects.link(cam); scene.camera = cam
cam.location = c + np.array([3.0,0,0]); look_at(cam, c); cd.ortho_scale = max(span_z*1.08/(1100/900), span_y*1.12)
scene.render.filepath = str(out / "original_full_clay_front.png"); bpy.ops.render.render(write_still=True); print("COMPARE_RENDERED original", flush=True)
for vn, off in (("side", (0,-3,0)), ("back", (-3,0,0)), ("three_quarter", (2.2,1.7,.18))):
    cam.location = c + np.array(off); look_at(cam, c)
    scene.render.filepath = str(out / f"original_full_clay_{vn}.png"); bpy.ops.render.render(write_still=True); print("COMPARE_RENDERED original", vn, flush=True)
cam.location = c + np.array([3.0,0,0]); look_at(cam, c)
# mark proposed deletion faces green
idx = mat0.copy(); idx[hide] = 2; me.polygons.foreach_set("material_index", idx); me.update()
scene.render.filepath = str(out / "proposed_delete_faces_green_front.png"); bpy.ops.render.render(write_still=True); print("COMPARE_RENDERED green", flush=True)
# show them hidden instead, materials 0/1 clay and 2 transparent
me.materials[2] = trans; me.update(); scene.render.filepath = str(out / "after_delete_front.png"); bpy.ops.render.render(write_still=True); print("COMPARE_RENDERED deleted", flush=True)
