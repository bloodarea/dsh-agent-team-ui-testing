"""Composite clay from the FINAL clean R7 merged mesh + label map + fitted Kanade trunk.

Labels come from the recorded R7 partition for the same merged SHA. The R7 body
below the neck is discarded; the high-poly R7 head above neck is kept. R7 hair,
clothes, shoes and ornaments are the untouched final-merged triangles (clay only).
"""
import argparse
import json
from pathlib import Path
import sys
import time

import bpy
import numpy as np
from mathutils import Vector


BOUNDS = {
    "anime": ([-0.2003, -0.2148, -0.49048], [0.2002, 0.2148, 0.48670]),
    "real": ([-0.0872, -0.169, -0.4072], [0.0787, 0.169, 0.4948]),
}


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


def make_object(name, coords, tris, face_mask, clay, smooth=True):
    faces = tris[face_mask]
    if not len(faces):
        return None, 0, 0
    used = np.unique(faces)
    remap = np.full(len(coords), -1, dtype=np.int32); remap[used] = np.arange(len(used), dtype=np.int32)
    v = coords[used].astype(np.float32); f = remap[faces].astype(np.int32)
    mesh = bpy.data.meshes.new(name + "Mesh")
    mesh.vertices.add(len(v)); mesh.vertices.foreach_set("co", v.ravel())
    mesh.loops.add(len(f) * 3); mesh.loops.foreach_set("vertex_index", f.ravel())
    mesh.polygons.add(len(f))
    mesh.polygons.foreach_set("loop_start", (np.arange(len(f), dtype=np.int32) * 3))
    mesh.polygons.foreach_set("loop_total", np.full(len(f), 3, dtype=np.int32))
    mesh.update(calc_edges=True)
    mesh.materials.append(clay)
    for p in mesh.polygons:
        p.use_smooth = smooth
    obj = bpy.data.objects.new(name, mesh); bpy.context.scene.collection.objects.link(obj)
    return obj, len(v), len(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--line", choices=["anime", "real"], required=True)
    ap.add_argument("--labels", required=True)
    ap.add_argument("--label-key", default="labels")
    ap.add_argument("--body-npz", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--neck-z", type=float, default=0.31)
    ap.add_argument("--samples", type=int, default=10)
    ap.add_argument("--views", default="front,three_quarter,side,back")
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    src = next(o for o in bpy.data.objects if o.type == "MESH")
    t0 = time.monotonic()
    me = src.data
    nv = len(me.vertices); nf = len(me.polygons)
    co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    mw = np.array(src.matrix_world, dtype=np.float64)
    coords = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    labels = np.load(args.labels)[args.label_key]
    if labels.shape[0] != nf:
        raise RuntimeError(f"label length {labels.shape} != faces {nf}")
    loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
    starts = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
    totals = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_total", totals)
    if not np.all(totals == 3):
        raise RuntimeError("source merged mesh expected triangles")
    tris = loops[starts[:, None] + np.arange(3)[None, :]]
    src.hide_render = True
    clay = make_clay(f"FinalFitClay_{args.line}")
    # labels 0 SKIN,1 HAIR,2 CLOTHING,3 SHOES,4 ORNAMENT (5 GLASSES on real)
    centroid_z = coords[tris][:, :, 2].mean(axis=1)
    specs = [
        ("R7FinalHair", labels == 1, True),
        ("R7FinalClothing", labels == 2, True),
        ("R7FinalShoes", labels == 3, True),
        ("R7FinalOrnament", labels == 4, True),
        ("R7FinalHeadSkin", (labels == 0) & (centroid_z >= args.neck_z), True),
    ]
    summary = {"source": bpy.data.filepath, "labels": args.labels, "neckZ": args.neck_z,
               "sourceCounts": {str(int(k)): int(v) for k, v in zip(*np.unique(labels, return_counts=True))},
               "parts": {}, "labelTimeSeconds": time.monotonic() - t0}
    for name, mask, smooth in specs:
        obj, v, f = make_object(name, coords, tris, mask, clay, smooth)
        summary["parts"][name] = {"vertices": v, "faces": f}
    # Fitted Kanade trunk without head.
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
    summary["parts"]["KanadeFittedBody"] = {"vertices": len(bv), "faces": len(bt)}
    # Render setup
    lo, hi = np.array(BOUNDS[args.line][0]), np.array(BOUNDS[args.line][1])
    c = (lo + hi) * 0.5; span = hi - lo
    scene.render.engine = "CYCLES"; scene.cycles.device = "CPU"; scene.cycles.samples = args.samples
    scene.cycles.use_denoising = True
    scene.render.image_settings.file_format = "PNG"; scene.render.image_settings.color_mode = "RGB"
    scene.view_settings.view_transform = "AgX"
    scene.render.resolution_x, scene.render.resolution_y = 900, 1100
    world = bpy.data.worlds[0] if bpy.data.worlds else bpy.data.worlds.new("W")
    scene.world = world; world.use_nodes = True
    bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None) or world.node_tree.nodes.new("ShaderNodeBackground")
    bg.inputs[0].default_value = (0.055, 0.065, 0.08, 1.0); bg.inputs[1].default_value = 0.55
    r = float(span[2])
    add_area("ffkey", (c[0] + 1.8*r, c[1] + 1.0*r, c[2] + 1.7*r), c, 150*r*r, 1.9*r, (1.0, 0.97, 0.93))
    add_area("fffill", (c[0] + 1.8*r, c[1] - 1.4*r, c[2] + 0.8*r), c, 75*r*r, 2.2*r, (0.88, 0.92, 1.0))
    add_area("ffrim", (c[0] - 1.5*r, c[1] + 0.2*r, c[2] + 1.4*r), c, 95*r*r, 1.8*r, (0.95, 0.97, 1.0))
    cd = bpy.data.cameras.new("FitCam"); cd.type = "ORTHO"
    cam = bpy.data.objects.new("FitCam", cd); scene.collection.objects.link(cam); scene.camera = cam
    scale = max(span[2] * 1.08 / (1100/900), span[1] * 1.12)
    views = {"front": (c + np.array([3.0, 0.0, 0.0]), c), "back": (c + np.array([-3.0, 0.0, 0.0]), c),
             "side": (c + np.array([0.0, -3.0, 0.0]), c), "three_quarter": (c + np.array([2.2, 1.7, 0.18]), c)}
    reports = []
    for name in args.views.split(","):
        loc, at = views[name]; cam.location = loc; look_at(cam, at)
        cd.ortho_scale = float(scale if name != "three_quarter" else scale * 1.08)
        scene.render.filepath = str(out / f"finalfit_{args.line}_{name}.png")
        t1 = time.monotonic(); bpy.ops.render.render(write_still=True)
        reports.append({"view": name, "path": scene.render.filepath, "seconds": time.monotonic() - t1})
        print("FINAL_FIT_RENDERED", args.line, name, reports[-1]["seconds"], flush=True)
    summary.update({"engine": "CYCLES_CPU", "samples": args.samples, "orthoScale": scale, "reports": reports,
                    "seconds": time.monotonic() - t0})
    (out / f"finalfit_{args.line}_report.json").write_text(json.dumps(summary, indent=2, ensure_ascii=True), encoding="utf-8")


if __name__ == "__main__":
    main()
