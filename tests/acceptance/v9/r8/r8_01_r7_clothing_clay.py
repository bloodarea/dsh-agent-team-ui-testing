"""Neutral clay render of one R7-02 split clothing part (in-memory only)."""
import argparse
import json
from pathlib import Path
import sys
import time

import bpy
import bmesh
import numpy as np
from mathutils import Vector


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def add_area(name, loc, target, power, size, color):
    data = bpy.data.lights.new(name, "AREA"); data.energy = power; data.shape = "DISK"
    data.size = size; data.color = color
    obj = bpy.data.objects.new(name, data); bpy.context.scene.collection.objects.link(obj)
    obj.location = loc; look_at(obj, target)
    return obj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--object", default="CLOTHING")
    ap.add_argument("--samples", type=int, default=20)
    ap.add_argument("--expect-front-axis", choices=["x", "y"], default="x")
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    target = bpy.data.objects[args.object]
    for o in bpy.data.objects:
        if o.type == "MESH" and o != target:
            o.hide_render = True
    target.hide_render = False
    # World-space bounds from actual vertices (object has a non-identity translation).
    mw = np.array(target.matrix_world, dtype=np.float64)
    co = np.empty(len(target.data.vertices) * 3, dtype=np.float32); target.data.vertices.foreach_get("co", co)
    p = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    lo, hi = p.min(0), p.max(0); c = (lo + hi) * 0.5; span = hi - lo
    clay = bpy.data.materials.new("R7ClayNeutral"); clay.use_nodes = True
    bsdf = next((n for n in clay.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = clay.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
        outnode = next((n for n in clay.node_tree.nodes if n.type == "OUTPUT_MATERIAL"), None) or clay.node_tree.nodes.new("ShaderNodeOutputMaterial")
        clay.node_tree.links.new(bsdf.outputs[0], outnode.inputs["Surface"])
    bsdf.inputs["Base Color"].default_value = (0.52, 0.54, 0.57, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.62
    # Replace material slots in place; clearing the slot list resets polygon
    # material indices and is not equivalent to R7-04's clay override.
    if target.data.materials:
        for i in range(len(target.data.materials)):
            target.data.materials[i] = clay
    else:
        target.data.materials.append(clay)
    for fa in target.data.polygons:
        fa.use_smooth = True
    # R7-02 rebuilt split objects without the original custom normals. Recompute
    # consistent outward winding/normals in memory for a meaningful clay check.
    bm = bmesh.new(); bm.from_mesh(target.data)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.to_mesh(target.data); bm.free(); target.data.update()
    scene.render.engine = "CYCLES"; scene.cycles.device = "CPU"; scene.cycles.samples = args.samples
    scene.cycles.use_denoising = True
    scene.render.image_settings.file_format = "PNG"; scene.render.image_settings.color_mode = "RGB"
    scene.view_settings.view_transform = "AgX"
    world = bpy.data.worlds[0] if bpy.data.worlds else bpy.data.worlds.new("W")
    scene.world = world; world.use_nodes = True
    bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None) or world.node_tree.nodes.new("ShaderNodeBackground")
    bg.inputs[0].default_value = (0.055, 0.065, 0.08, 1.0); bg.inputs[1].default_value = 0.55
    r = max(float(span.max()), 0.3)
    add_area("r7clay_key", (c[0] + 1.8*r, c[1] + 1.2*r, c[2] + 1.8*r), c, 160.0*r*r, 2.2*r, (1.0, 0.97, 0.93))
    add_area("r7clay_fill", (c[0] + 1.6*r, c[1] - 1.5*r, c[2] + 0.8*r), c, 80.0*r*r, 2.4*r, (0.88, 0.92, 1.0))
    add_area("r7clay_rim", (c[0] - 1.6*r, c[1] + 0.3*r, c[2] + 1.5*r), c, 100.0*r*r, 2.0*r, (0.95, 0.97, 1.0))
    camera = bpy.data.cameras.new("R7ClayCam"); camera.type = "ORTHO"
    cam = bpy.data.objects.new("R7ClayCam", camera); scene.collection.objects.link(cam); scene.camera = cam
    # R7 front axis +X. camera position on +X sees the face/front; depth enters -X.
    views = {
        "front": (c + np.array([3.0, 0.0, 0.0]), c, max(span[1], span[2]) * 1.22),
        "back": (c + np.array([-3.0, 0.0, 0.0]), c, max(span[1], span[2]) * 1.22),
        "three_quarter": (c + np.array([2.2, 1.7, 0.25]), c, max(span[1], span[2], span[0]) * 1.35),
    }
    reports = []
    for name, (loc, at, scale) in views.items():
        cam.location = loc; look_at(cam, at); camera.ortho_scale = float(scale)
        scene.render.resolution_x, scene.render.resolution_y = 900, 1200
        scene.render.filepath = str(out / f"r7_{args.object.lower()}_{name}.png")
        t0 = time.monotonic(); bpy.ops.render.render(write_still=True)
        reports.append({"view": name, "path": scene.render.filepath, "seconds": time.monotonic() - t0})
        print("R7_CLAY_RENDERED", name, reports[-1]["seconds"], flush=True)
    (out / "r7-clothing-clay-report.json").write_text(json.dumps({
        "source": bpy.data.filepath, "object": args.object, "triangles": len(target.data.polygons),
        "boundsMin": lo.tolist(), "boundsMax": hi.tolist(), "engine": "CYCLES_CPU", "samples": args.samples,
        "reports": reports}, indent=2, ensure_ascii=True), encoding="utf-8")


if __name__ == "__main__":
    main()
