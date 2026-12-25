"""Composite clay check: R7 reference garments/hair/shoes over fitted Kanade body."""
import argparse
import json
from pathlib import Path
import sys
import time

import bpy
import bmesh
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


def make_clay(name="FitClay"):
    clay = bpy.data.materials.new(name); clay.use_nodes = True
    bsdf = next((n for n in clay.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = clay.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
        out = next((n for n in clay.node_tree.nodes if n.type == "OUTPUT_MATERIAL"), None) or clay.node_tree.nodes.new("ShaderNodeOutputMaterial")
        clay.node_tree.links.new(bsdf.outputs[0], out.inputs["Surface"])
    bsdf.inputs["Base Color"].default_value = (0.52, 0.54, 0.57, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.62
    return clay


def assign_clay(obj, clay, smooth=False):
    if obj.data.materials:
        for i in range(len(obj.data.materials)):
            obj.data.materials[i] = clay
    else:
        obj.data.materials.append(clay)
    # R7-02 split shells lost original custom normals; flat shade removes
    # smooth-normal streaks so the actual cut geometry can be inspected.
    for p in obj.data.polygons:
        p.use_smooth = smooth


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--line", choices=["anime", "real"], required=True)
    ap.add_argument("--body-npz", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--samples", type=int, default=12)
    ap.add_argument("--views", default="front,three_quarter,side,back")
    ap.add_argument("--r7-head-cut", type=float, default=None,
                    help="keep R7 SKIN faces above this world Z as high-poly head")
    ap.add_argument("--body-color", default="")
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    lo, hi = np.array(BOUNDS[args.line][0]), np.array(BOUNDS[args.line][1])
    c = (lo + hi) * 0.5; span = hi - lo
    clay = make_clay(f"FitClay_{args.line}")
    visible = []
    # Optional high-poly R7 head/neck from the SKIN object, cut above neck Z.
    # Do not use Kanade's head in this mode.
    if args.r7_head_cut is not None and bpy.data.objects.get("SKIN") is not None:
        src = bpy.data.objects["SKIN"]
        mw = np.array(src.matrix_world, dtype=np.float64)
        head = src.copy(); head.data = src.data.copy(); head.name = "R7HighPolyHeadSkinCut"
        scene.collection.objects.link(head)
        bm = bmesh.new(); bm.from_mesh(head.data); bm.faces.ensure_lookup_table()
        remove = []
        for f in bm.faces:
            local_c = np.array(f.calc_center_median(), dtype=np.float64)
            world_z = (mw[:3, :3] @ local_c + mw[:3, 3])[2]
            if world_z < args.r7_head_cut:
                remove.append(f)
        bmesh.ops.delete(bm, geom=remove, context="FACES")
        bm.to_mesh(head.data); bm.free(); head.data.update()
        assign_clay(head, clay, smooth=True)
        src.hide_render = True
        print("R7_HEAD_CUT", args.r7_head_cut, "kept_faces", len(head.data.polygons), flush=True)
    for o in bpy.data.objects:
        if o.type == "MESH":
            if o.name == "SKIN":
                o.hide_render = True
                continue
            o.hide_render = False
            assign_clay(o, clay, smooth=(o.name == "R7HighPolyHeadSkinCut"))
            visible.append(o.name)
    # New simple fitted body object from exported posed arrays.
    data = np.load(args.body_npz)
    verts = data["vertices"].astype(np.float64); tris = data["triangles"].astype(np.int32)
    mesh = bpy.data.meshes.new("KanadeFittedBodyMesh")
    mesh.from_pydata([tuple(v) for v in verts.tolist()], [], [tuple(int(i) for i in t.tolist()) for t in tris])
    mesh.update()
    body_obj = bpy.data.objects.new("KanadeFittedBody", mesh)
    scene.collection.objects.link(body_obj)
    body_clay = clay
    if args.body_color:
        rgb = tuple(float(x) for x in args.body_color.split(","))
        body_clay = make_clay(f"BodyColor_{args.line}")
        b = next(n for n in body_clay.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        b.inputs["Base Color"].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
    mesh.materials.append(body_clay)
    for p in mesh.polygons:
        p.use_smooth = True
    # R7 orientation: front +X. Camera on +X sees front; depth vector points toward +X.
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
    add_area("fitkey", (c[0] + 1.8*r, c[1] + 1.0*r, c[2] + 1.7*r), c, 150*r*r, 1.9*r, (1.0, 0.97, 0.93))
    add_area("fitfill", (c[0] + 1.8*r, c[1] - 1.4*r, c[2] + 0.8*r), c, 75*r*r, 2.2*r, (0.88, 0.92, 1.0))
    add_area("fitrim", (c[0] - 1.5*r, c[1] + 0.2*r, c[2] + 1.4*r), c, 95*r*r, 1.8*r, (0.95, 0.97, 1.0))
    cam_data = bpy.data.cameras.new("FitCam"); cam_data.type = "ORTHO"
    cam = bpy.data.objects.new("FitCam", cam_data); scene.collection.objects.link(cam); scene.camera = cam
    scale = max(span[2] * 1.05 / (1100/900), span[1] * 1.08)
    views = {
        "front": (c + np.array([3.0, 0.0, 0.0]), c),
        "back": (c + np.array([-3.0, 0.0, 0.0]), c),
        "side": (c + np.array([0.0, -3.0, 0.0]), c),
        "three_quarter": (c + np.array([2.2, 1.7, 0.18]), c),
    }
    reports = []
    for name in args.views.split(","):
        loc, at = views[name]
        cam.location = loc; look_at(cam, at); cam_data.ortho_scale = float(scale if name != "three_quarter" else scale*1.08)
        scene.render.filepath = str(out / f"fit_{args.line}_{name}.png")
        t0 = time.monotonic(); bpy.ops.render.render(write_still=True)
        reports.append({"view": name, "path": scene.render.filepath, "seconds": time.monotonic() - t0})
        print("FIT_CLAY_RENDERED", args.line, name, reports[-1]["seconds"], flush=True)
    (out / f"fit_{args.line}_report.json").write_text(json.dumps({
        "source": bpy.data.filepath, "line": args.line, "bodyNpz": args.body_npz, "materials": "uniform clay override",
        "r7Visible": visible, "r7SkinHidden": True, "engine": "CYCLES_CPU", "samples": args.samples,
        "orthoScale": scale, "reports": reports}, indent=2, ensure_ascii=True), encoding="utf-8")


if __name__ == "__main__":
    main()
