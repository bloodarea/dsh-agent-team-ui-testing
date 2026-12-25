"""Render a few full-character poses from the v6 anime rig for visual
regression (outward elbows, wrist, head turn, lifted leg via D-bones)."""
import argparse, sys, math
from pathlib import Path
import bpy
from mathutils import Vector
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("--samples", type=int, default=6); args = ap.parse_args()
out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
scene = bpy.context.scene; arm = bpy.data.objects["Kanade-Original-Skin-Base_arm"]; cam = bpy.data.objects["FitCam"]
scene.camera = cam; scene.render.engine = "CYCLES"; scene.cycles.device = "CPU"; scene.cycles.samples = args.samples; scene.cycles.use_denoising = True
scene.render.resolution_x, scene.render.resolution_y = 900, 1100; scene.view_settings.view_transform = "AgX"
def look_at(o, t): o.rotation_euler = (Vector(t)-o.location).to_track_quat("-Z","Y").to_euler()
c = Vector((-0.00005,0,-0.0019)); cam.location = c + Vector((3,0,0)); look_at(cam,c); cam.data.ortho_scale = .86
def reset():
    for pb in arm.pose.bones: pb.rotation_euler=(0,0,0)
def render(name):
    bpy.context.view_layer.update(); scene.render.filepath=str(out/name); bpy.ops.render.render(write_still=True); print("MULTIPOSE_RENDERED",name,flush=True)
def rot(bone, xyz):
    pb=arm.pose.bones[bone]; pb.rotation_mode="XYZ"; pb.rotation_euler=tuple(math.radians(a) for a in xyz)
reset(); render("01_rest.png")
rot("ひじ.L",(0,0,-25)); rot("ひじ.R",(0,0,25)); render("02_elbows_out_both.png")
reset(); rot("手首.L",(0,0,-20)); rot("手首.R",(0,0,20)); render("03_wrists_out_both.png")
reset(); rot("頭",(0,15,0)); render("04_head_turn.png")
reset(); rot("足D.L",(15,0,0)); rot("ひざD.L",(15,0,0)); render("05_left_leg_lift.png")
print("MULTIPOSE_DONE", flush=True)
