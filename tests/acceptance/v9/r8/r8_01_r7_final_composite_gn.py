"""Clean-normal composite: keep final R7 merged mesh, delete only old body via
Geometry Nodes using a precomputed face attribute, then overlay fitted Kanade trunk.
This preserves the original custom normals and all R7 surface detail.
"""
import argparse
import json
from pathlib import Path
import sys
import time

import bpy
import numpy as np
from mathutils import Vector


BOUNDS = {"anime": ([-0.2003, -0.2148, -0.49048], [0.2002, 0.2148, 0.48670]),
          "real": ([-0.0872, -0.169, -0.4072], [0.0787, 0.169, 0.4948])}


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def add_area(name, loc, target, power, size, color):
    d = bpy.data.lights.new(name, "AREA"); d.energy = power; d.shape = "DISK"; d.size = size; d.color = color
    o = bpy.data.objects.new(name, d); bpy.context.scene.collection.objects.link(o)
    o.location = loc; look_at(o, target); return o


def make_clay(name):
    m = bpy.data.materials.new(name); m.use_nodes = True
    bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = m.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
        out = next((n for n in m.node_tree.nodes if n.type == "OUTPUT_MATERIAL"), None) or m.node_tree.nodes.new("ShaderNodeOutputMaterial")
        m.node_tree.links.new(bsdf.outputs[0], out.inputs["Surface"])
    bsdf.inputs["Base Color"].default_value = (0.52, 0.54, 0.57, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.62
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--line", choices=["anime", "real"], required=True)
    ap.add_argument("--labels", required=True)
    ap.add_argument("--body-npz", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--neck-z", type=float, default=0.31)
    ap.add_argument("--samples", type=int, default=10)
    ap.add_argument("--engine", choices=["CYCLES", "BLENDER_EEVEE"], default="CYCLES")
    ap.add_argument("--views", default="front,three_quarter,side,back")
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    src = next(o for o in bpy.data.objects if o.type == "MESH")
    me = src.data
    t0 = time.monotonic()
    nf = len(me.polygons)
    labels = np.load(args.labels)["labels"]
    if len(labels) != nf:
        raise RuntimeError(f"labels {len(labels)} != faces {nf}")
    # Face centroid Z in world space.
    nv = len(me.vertices)
    co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    mw = np.array(src.matrix_world, dtype=np.float64)
    coords = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
    starts = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
    totals = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_total", totals)
    if not np.all(totals == 3):
        raise RuntimeError("expected triangles in merged reference")
    tris = loops[starts[:, None] + np.arange(3)[None, :]]
    zc = coords[tris][:, :, 2].mean(axis=1)
    # Delete old R7 body skin below neck. Keep all hair/clothes/shoes/ornaments and
    # the high-poly R7 head skin above neck.
    delete_mask = (labels == 0) & (zc < args.neck_z)
    attr = me.attributes.get("r8_delete_old_body")
    if attr is None:
        attr = me.attributes.new("r8_delete_old_body", "FLOAT", "FACE")
    attr.data.foreach_set("value", delete_mask.astype(np.float32))
    me.update()
    # Geometry Nodes non-destructive face deletion; all other geometry and custom
    # normals stay in the original mesh data.
    ng = bpy.data.node_groups.new("R8DeleteOldBody", "GeometryNodeTree")
    ng.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    gin = ng.nodes.new("NodeGroupInput"); gout = ng.nodes.new("NodeGroupOutput")
    dg = ng.nodes.new("GeometryNodeDeleteGeometry"); dg.domain = "FACE"; dg.mode = "ALL"
    na = ng.nodes.new("GeometryNodeInputNamedAttribute"); na.data_type = "FLOAT"
    na.inputs["Name"].default_value = "r8_delete_old_body"
    ng.links.new(gin.outputs[0], dg.inputs["Geometry"])
    ng.links.new(na.outputs["Attribute"], dg.inputs["Selection"])
    ng.links.new(dg.outputs[0], gout.inputs[0])
    mod = src.modifiers.new("R8DeleteOldBody", "NODES"); mod.node_group = ng
    # Uniform clay without touching topology or normals.
    clay = make_clay(f"GNClay_{args.line}")
    if me.materials:
        for i in range(len(me.materials)):
            me.materials[i] = clay
    else:
        me.materials.append(clay)
    # Add fitted Kanade trunk without head as separate object.
    d = np.load(args.body_npz); bv = d["vertices"].astype(np.float32); bt = d["triangles"].astype(np.int32)
    bm = bpy.data.meshes.new("KanadeFittedBodyMesh")
    bm.vertices.add(len(bv)); bm.vertices.foreach_set("co", bv.ravel())
    bm.loops.add(len(bt) * 3); bm.loops.foreach_set("vertex_index", bt.ravel())
    bm.polygons.add(len(bt)); bm.polygons.foreach_set("loop_start", (np.arange(len(bt), dtype=np.int32) * 3))
    bm.polygons.foreach_set("loop_total", np.full(len(bt), 3, dtype=np.int32)); bm.update(calc_edges=True)
    bm.materials.append(clay)
    for p in bm.polygons:
        p.use_smooth = True
    bo = bpy.data.objects.new("KanadeFittedBody", bm); scene.collection.objects.link(bo)
    # Render setup
    lo, hi = np.array(BOUNDS[args.line][0]), np.array(BOUNDS[args.line][1])
    c = (lo + hi) * 0.5; span = hi - lo
    scene.render.engine = args.engine
    if args.engine == "CYCLES":
        scene.cycles.device = "CPU"; scene.cycles.samples = args.samples; scene.cycles.use_denoising = True
    else:
        scene.eevee.taa_render_samples = args.samples
    scene.render.image_settings.file_format = "PNG"; scene.render.image_settings.color_mode = "RGB"
    scene.view_settings.view_transform = "AgX"
    scene.render.resolution_x, scene.render.resolution_y = 900, 1100
    world = bpy.data.worlds[0] if bpy.data.worlds else bpy.data.worlds.new("W")
    scene.world = world; world.use_nodes = True
    bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None) or world.node_tree.nodes.new("ShaderNodeBackground")
    bg.inputs[0].default_value = (0.055, 0.065, 0.08, 1.0); bg.inputs[1].default_value = 0.55
    r = float(span[2])
    add_area("gnkey", (c[0] + 1.8*r, c[1] + 1.0*r, c[2] + 1.7*r), c, 150*r*r, 1.9*r, (1.0, 0.97, 0.93))
    add_area("gnfill", (c[0] + 1.8*r, c[1] - 1.4*r, c[2] + 0.8*r), c, 75*r*r, 2.2*r, (0.88, 0.92, 1.0))
    add_area("gnrim", (c[0] - 1.5*r, c[1] + 0.2*r, c[2] + 1.4*r), c, 95*r*r, 1.8*r, (0.95, 0.97, 1.0))
    cd = bpy.data.cameras.new("FitCam"); cd.type = "ORTHO"
    cam = bpy.data.objects.new("FitCam", cd); scene.collection.objects.link(cam); scene.camera = cam
    scale = max(span[2] * 1.08 / (1100/900), span[1] * 1.12)
    views = {"front": (c + np.array([3.0, 0.0, 0.0]), c), "back": (c + np.array([-3.0, 0.0, 0.0]), c),
             "side": (c + np.array([0.0, -3.0, 0.0]), c), "three_quarter": (c + np.array([2.2, 1.7, 0.18]), c)}
    reports = []
    for name in args.views.split(","):
        loc, at = views[name]; cam.location = loc; look_at(cam, at)
        cd.ortho_scale = float(scale if name != "three_quarter" else scale * 1.08)
        scene.render.filepath = str(out / f"gnfit_{args.line}_{name}.png")
        t1 = time.monotonic(); bpy.ops.render.render(write_still=True)
        reports.append({"view": name, "path": scene.render.filepath, "seconds": time.monotonic() - t1})
        print("GN_FIT_RENDERED", args.line, name, reports[-1]["seconds"], flush=True)
    (out / f"gnfit_{args.line}_report.json").write_text(json.dumps({
        "source": bpy.data.filepath, "sourceHasCustomNormals": bool(me.has_custom_normals),
        "labels": args.labels, "neckZ": args.neck_z, "deletedOldBodyFaces": int(delete_mask.sum()),
        "retainedFaces": int((~delete_mask).sum()), "bodyNpz": args.body_npz, "engine": "CYCLES_CPU",
        "samples": args.samples, "reports": reports, "seconds": time.monotonic() - t0}, indent=2, ensure_ascii=True), encoding="utf-8")


if __name__ == "__main__":
    main()
