"""Clay render a material subset of the supplied Kanade package (rest pose, in memory)."""
import argparse
import json
from pathlib import Path
import sys
import time

import bpy
import bmesh
from mathutils import Vector


VIEWS = [
    ("front", (0.0, -4.0, 0.77), (0.0, -0.03, 0.77), 1.78, (900, 1200)),
    ("three_quarter", (2.6, -3.1, 1.05), (0.0, -0.01, 0.77), 1.78, (900, 1200)),
]


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def add_area(name, loc, target, power, size, color):
    data = bpy.data.lights.new(name, "AREA"); data.energy = power; data.shape = "DISK"; data.size = size; data.color = color
    obj = bpy.data.objects.new(name, data); bpy.context.scene.collection.objects.link(obj)
    obj.location = loc; look_at(obj, target)
    return obj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--materials", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--samples", type=int, default=16)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    arm = bpy.data.objects.get("Kanade-Original-Skin-Base_arm")
    if arm:
        arm.hide_render = True; arm.data.pose_position = "REST"
    obj = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]
    me = obj.data
    keep_names = set(args.materials.split(","))
    mats = [s.material.name if s.material else "" for s in obj.material_slots]
    keep_slots = {i for i, n in enumerate(mats) if n in keep_names}
    if not keep_slots:
        raise RuntimeError("no matching materials")
    bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
    remove = [f for f in bm.faces if f.material_index not in keep_slots]
    before_faces = len(bm.faces)
    bmesh.ops.delete(bm, geom=remove, context="FACES")
    bm.to_mesh(me); bm.free(); me.update()
    clay = bpy.data.materials.new("OutfitClayNeutral"); clay.use_nodes = True
    bsdf = next((n for n in clay.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = clay.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
        outnode = next((n for n in clay.node_tree.nodes if n.type == "OUTPUT_MATERIAL"), None) or clay.node_tree.nodes.new("ShaderNodeOutputMaterial")
        clay.node_tree.links.new(bsdf.outputs[0], outnode.inputs["Surface"])
    bsdf.inputs["Base Color"].default_value = (0.52, 0.54, 0.57, 1.0); bsdf.inputs["Roughness"].default_value = 0.62
    me.materials.clear(); me.materials.append(clay)
    for p in me.polygons:
        p.material_index = 0; p.use_smooth = True
    scene.render.engine = "CYCLES"; scene.cycles.device = "CPU"; scene.cycles.samples = args.samples
    scene.cycles.use_denoising = True
    scene.render.image_settings.file_format = "PNG"; scene.render.image_settings.color_mode = "RGB"
    scene.view_settings.view_transform = "AgX"
    world = bpy.data.worlds[0] if bpy.data.worlds else bpy.data.worlds.new("W")
    scene.world = world; world.use_nodes = True
    bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None) or world.node_tree.nodes.new("ShaderNodeBackground")
    bg.inputs[0].default_value = (0.055, 0.065, 0.08, 1.0); bg.inputs[1].default_value = 0.55
    add_area("okey", (2.2, -3.0, 2.5), (0.0, 0.0, 1.0), 420.0, 2.6, (1.0, 0.97, 0.93))
    add_area("ofill", (-2.8, -2.2, 1.4), (0.0, 0.0, 0.85), 180.0, 3.0, (0.88, 0.92, 1.0))
    add_area("orim", (0.4, 2.8, 2.2), (0.0, 0.0, 1.0), 300.0, 2.2, (0.95, 0.97, 1.0))
    cam_data = bpy.data.cameras.new("OutfitClayCam"); cam_data.type = "ORTHO"
    cam = bpy.data.objects.new("OutfitClayCam", cam_data); scene.collection.objects.link(cam); scene.camera = cam
    reports = []
    for name, loc, target, scale, size in VIEWS:
        cam.location = loc; look_at(cam, target); cam_data.ortho_scale = scale
        scene.render.resolution_x, scene.render.resolution_y = size
        scene.render.filepath = str(out / f"{args.label}_{name}.png")
        t0 = time.monotonic(); bpy.ops.render.render(write_still=True)
        reports.append({"view": name, "path": scene.render.filepath, "seconds": time.monotonic() - t0})
        print("OUTFIT_CLAY_RENDERED", name, reports[-1]["seconds"], flush=True)
    (out / f"{args.label}-report.json").write_text(json.dumps({
        "source": bpy.data.filepath, "label": args.label, "keptMaterials": [mats[i] for i in sorted(keep_slots)],
        "facesBefore": before_faces, "facesAfter": len(me.polygons), "engine": "CYCLES_CPU", "samples": args.samples,
        "reports": reports}, indent=2, ensure_ascii=True), encoding="utf-8")


if __name__ == "__main__":
    main()
