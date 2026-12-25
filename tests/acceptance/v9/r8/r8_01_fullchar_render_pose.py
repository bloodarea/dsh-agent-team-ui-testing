"""Render rest and one elbow bend from an existing full-character rig blend."""
import argparse, sys, math
from pathlib import Path
import bpy
from mathutils import Vector
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("--samples", type=int, default=6); ap.add_argument("--deg", type=float, default=25.0); args = ap.parse_args()
out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
scene = bpy.context.scene; arm = bpy.data.objects["Kanade-Original-Skin-Base_arm"]; cam = bpy.data.objects.get("FitCam")
if cam is None: raise RuntimeError("FitCam missing")
scene.camera = cam; scene.render.engine = "CYCLES"; scene.cycles.device = "CPU"; scene.cycles.samples = args.samples; scene.cycles.use_denoising = True
scene.render.resolution_x, scene.render.resolution_y = 900, 1100; scene.view_settings.view_transform = "AgX"
def look_at(o, t): o.rotation_euler = (Vector(t)-o.location).to_track_quat("-Z","Y").to_euler()
c = Vector((-0.00005,0,-0.0019))
def render(name, view="front"):
    cam.location = c + {"front": Vector((3,0,0)), "three_quarter": Vector((2.2,1.7,.18)), "side": Vector((0,-3,0)), "back": Vector((-3,0,0))}[view]
    look_at(cam,c); cam.data.ortho_scale=.86; scene.render.filepath=str(out/name); bpy.ops.render.render(write_still=True); print("POSE_RENDERED",name,flush=True)
for pb in arm.pose.bones: pb.rotation_euler=(0,0,0)
bpy.context.view_layer.update(); render("v2_rest_front.png")
pb=arm.pose.bones["ひじ.L"]; pb.rotation_mode="XYZ"; pb.rotation_euler=(0,0,math.radians(args.deg)); bpy.context.view_layer.update()
render("v2_bend_elbow_front.png"); render("v2_bend_elbow_three_quarter.png","three_quarter")
