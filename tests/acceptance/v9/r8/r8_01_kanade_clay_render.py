"""Neutral clay geometry renders of the Kanade quad body (in-memory scene only)."""
import argparse
import json
import math
from pathlib import Path
import sys
import time

import bpy
from mathutils import Vector, Matrix


VIEWS = [
    ("front", (0.0, -4.0, 0.76), (0.0, -0.03, 0.76), 1.78, (900, 1200)),
    ("three_quarter", (2.6, -3.1, 1.05), (0.0, -0.01, 0.76), 1.78, (900, 1200)),
    ("side", (4.0, -0.02, 0.76), (0.0, -0.03, 0.76), 1.78, (900, 1200)),
    ("side_hand_hip_closeup", (4.0, -0.02, 0.95), (0.0, -0.03, 0.95), 0.52, (900, 900)),
    ("back", (0.0, 4.0, 0.76), (0.0, -0.03, 0.76), 1.78, (900, 1200)),
    ("face_closeup", (0.0, -3.0, 1.385), (0.0, -0.035, 1.385), 0.43, (900, 900)),
    ("armpit_L_closeup", (0.10, -3.0, 1.205), (0.105, -0.02, 1.205), 0.48, (900, 900)),
    ("elbow_L_closeup", (0.29, -3.0, 1.065), (0.295, -0.02, 1.065), 0.36, (900, 900)),
    ("knee_L_closeup", (0.06, -3.0, 0.485), (0.06, -0.015, 0.485), 0.36, (900, 900)),
]


def look_at(obj, target):
    direction = Vector(target) - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def add_area(name, loc, target, power, size, color):
    data = bpy.data.lights.new(name, "AREA")
    data.energy = power; data.shape = "DISK"; data.size = size; data.color = color
    obj = bpy.data.objects.new(name, data); bpy.context.scene.collection.objects.link(obj)
    obj.location = loc; look_at(obj, target)
    return obj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--views", default="")
    ap.add_argument("--samples", type=int, default=24)
    ap.add_argument("--pose", default="", help="optional label|bone|axis|degrees")
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    body = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]
    arm = bpy.data.objects.get("Kanade-Original-Skin-Base_arm")
    if arm:
        arm.hide_render = True
        arm.data.pose_position = "POSE" if args.pose else "REST"
        if args.pose:
            # Drop the supplied file's saved 90-degree shoulder presentation pose.
            for pb in arm.pose.bones:
                pb.matrix_basis = Matrix.Identity(4)
            bpy.context.view_layer.update()
    prefix = "clay"
    pose_meta = None
    if args.pose:
        label, bone, axis, deg = args.pose.split("|")
        pb = arm.pose.bones[bone]
        pb.rotation_mode = "XYZ"
        e = pb.rotation_euler.copy()
        idx = {"X": 0, "Y": 1, "Z": 2}[axis]
        e[idx] = math.radians(math.degrees(e[idx]) + float(deg))
        pb.rotation_euler = e
        bpy.context.view_layer.update()
        prefix = f"pose_{label}"
        pose_meta = {"label": label, "bone": bone, "axis": axis, "angleDeg": float(deg)}
    # Hide anything that is not body mesh or lights/camera.
    body.hide_render = False
    clay = bpy.data.materials.new("ClayNeutral_Gray"); clay.use_nodes = True
    bsdf = next((n for n in clay.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = clay.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
        out = next((n for n in clay.node_tree.nodes if n.type == "OUTPUT_MATERIAL"), None)
        if out is None:
            out = clay.node_tree.nodes.new("ShaderNodeOutputMaterial")
        clay.node_tree.links.new(bsdf.outputs[0], out.inputs["Surface"])
    bsdf.inputs["Base Color"].default_value = (0.52, 0.54, 0.57, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.62
    bsdf.inputs["Metallic"].default_value = 0.0
    for slot in body.material_slots:
        slot.material = clay
    body.data.materials.clear()
    body.data.materials.append(clay)
    # Faces retain material indices beyond active slots; make all use slot 0.
    for p in body.data.polygons:
        p.material_index = 0
    for p in body.data.polygons:
        p.use_smooth = True
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = args.samples
    scene.cycles.use_denoising = True
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.view_settings.view_transform = "AgX"
    world = bpy.data.worlds.new("ClayWorld") if not bpy.data.worlds else bpy.data.worlds[0]
    scene.world = world; world.use_nodes = True
    bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg is None:
        bg = world.node_tree.nodes.new("ShaderNodeBackground")
        out = next((n for n in world.node_tree.nodes if n.type == "OUTPUT_WORLD"), None)
        if out is None:
            out = world.node_tree.nodes.new("ShaderNodeOutputWorld")
        world.node_tree.links.new(bg.outputs[0], out.inputs["Surface"])
    bg.inputs[0].default_value = (0.055, 0.065, 0.08, 1.0); bg.inputs[1].default_value = 0.55
    add_area("clay_key", (2.2, -3.0, 2.5), (0.0, 0.0, 1.0), 420.0, 2.6, (1.0, 0.97, 0.93))
    add_area("clay_fill", (-2.8, -2.2, 1.4), (0.0, 0.0, 0.85), 180.0, 3.0, (0.88, 0.92, 1.0))
    add_area("clay_rim", (0.4, 2.8, 2.2), (0.0, 0.0, 1.0), 300.0, 2.2, (0.95, 0.97, 1.0))
    cam_data = bpy.data.cameras.new("ClayCam"); cam_data.type = "ORTHO"
    cam = bpy.data.objects.new("ClayCam", cam_data); scene.collection.objects.link(cam)
    scene.camera = cam
    wanted = set(args.views.split(",")) if args.views else None
    reports = []
    for name, loc, target, scale, size in VIEWS:
        if wanted and name not in wanted:
            continue
        cam.location = loc; look_at(cam, target); cam_data.ortho_scale = scale
        scene.render.resolution_x, scene.render.resolution_y = size
        scene.render.resolution_percentage = 100
        scene.render.filepath = str(out / f"{prefix}_{name}.png")
        t0 = time.monotonic()
        bpy.ops.render.render(write_still=True)
        reports.append({"view": name, "path": scene.render.filepath, "seconds": time.monotonic() - t0,
                        "orthoScale": scale, "resolution": list(size), "samples": args.samples})
        print("CLAY_RENDERED", name, reports[-1]["seconds"], flush=True)
    report_name = "clay-render-report.json" if not args.pose else f"clay-render-report_{prefix}.json"
    (out / report_name).write_text(json.dumps({"engine": "CYCLES_CPU", "pose": pose_meta,
                                                              "viewTransform": "AgX", "samples": args.samples,
                                                              "reports": reports}, indent=2, ensure_ascii=True), encoding="utf-8")


if __name__ == "__main__":
    main()
