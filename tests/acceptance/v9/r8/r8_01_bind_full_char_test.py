"""First complete-character rig test for the anime line.
Start from the wrist-repaired rigged Kanade body, append the R7 high-poly
head/hair/clothes mask object from the final inspection candidate, transfer
skin weights from the fitted body to the whole R7 mesh (nearest surface,
matching bone groups), add the armature modifier, render rest and a bend pose."""
import argparse
import json
import math
from pathlib import Path
import sys
import time

import bpy
import numpy as np
from mathutils import Vector

ap = argparse.ArgumentParser()
ap.add_argument("--r7-candidate", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--render-dir", required=True)
ap.add_argument("--samples", type=int, default=6)
args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
out = Path(args.out); rendir = Path(args.render_dir); rendir.mkdir(parents=True, exist_ok=True)
scene = bpy.context.scene
body = bpy.data.objects["FittedRiggedBody"]; arm = bpy.data.objects["Kanade-Original-Skin-Base_arm"]

def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()

# Append the R7 masked character mesh and its materials.
with bpy.data.libraries.load(args.r7_candidate, link=False) as (src, dst):
    if "R7AnimeMerged" not in src.objects:
        raise RuntimeError(f"R7AnimeMerged missing in {args.r7_candidate}: {src.objects}")
    dst.objects = ["R7AnimeMerged"]
r7 = next(o for o in dst.objects if o is not None and o.name.startswith("R7AnimeMerged"))
scene.collection.objects.link(r7); r7.hide_render = False
print("APPENDED", r7.name, len(r7.data.vertices), len(r7.data.polygons), [m.name for m in r7.data.materials], flush=True)
# Create matching target groups for data transfer.
for vg in body.vertex_groups:
    if vg.name not in r7.vertex_groups:
        r7.vertex_groups.new(name=vg.name)
print("TARGET_GROUPS", len(r7.vertex_groups), flush=True)
# Weight transfer by nearest source surface; source groups and destination groups match by name.
mod = r7.modifiers.new("R8SkinWeightTransfer", "DATA_TRANSFER")
mod.object = body; mod.use_vert_data = True; mod.data_types_verts = {"VGROUP_WEIGHTS"}
mod.vert_mapping = "POLYINTERP_NEAREST"
mod.layers_vgroup_select_src = "ALL"; mod.layers_vgroup_select_dst = "NAME"
bpy.context.view_layer.objects.active = r7; r7.select_set(True)
t0 = time.monotonic()
bpy.ops.object.modifier_apply(modifier=mod.name)
print("TRANSFER_APPLIED", round(time.monotonic() - t0, 1), "mods", [m.name for m in r7.modifiers], flush=True)
am = r7.modifiers.new("KanadeArmatureFull", "ARMATURE"); am.object = arm

# Append lights and camera if not already present.
names = {"FitCam", "mkey", "mfill", "mrim"}
need = [n for n in names if n not in bpy.data.objects]
if need:
    with bpy.data.libraries.load(args.r7_candidate, link=False) as (src, dst):
        dst.objects = [n for n in need if n in src.objects]
    for o in dst.objects:
        if o is not None:
            scene.collection.objects.link(o)
cam = bpy.data.objects.get("FitCam")
if cam: scene.camera = cam
scene.render.engine = "CYCLES"; scene.cycles.device = "CPU"; scene.cycles.samples = args.samples; scene.cycles.use_denoising = True
scene.render.resolution_x, scene.render.resolution_y = 900, 1100
scene.view_settings.view_transform = "AgX"

def render(name, view="front", zc=0.0438, scale=0.797):
    if cam is None: return
    c = Vector((0.0, 0.0, zc))
    loc = c + {"front": Vector((3,0,0)), "three_quarter": Vector((2.2,1.7,0.18)), "side": Vector((0,-3,0)), "back": Vector((-3,0,0))}[view]
    cam.location = loc; look_at(cam, c); cam.data.ortho_scale = scale
    scene.render.filepath = str(rendir / name)
    bpy.ops.render.render(write_still=True); print("FULLCHAR_RENDERED", name, flush=True)

# Rest render first.
scene.render.filepath = str(rendir / "rest_front.png"); render("rest_front.png")
# Bend left elbow 25 degrees as before; render front and 3/4.
pb = arm.pose.bones["ひじ.L"]; pb.rotation_mode = "XYZ"; pb.rotation_euler = (0.0, 0.0, math.radians(25.0))
bpy.context.view_layer.update(); render("bend_elbow_front.png")
render("bend_elbow_three_quarter.png", "three_quarter")
pb.rotation_euler = (0.0, 0.0, 0.0); bpy.context.view_layer.update()
bpy.ops.wm.save_as_mainfile(filepath=str(out), check_existing=False, compress=False)
print("FULLCHAR_SAVED", str(out), flush=True)
