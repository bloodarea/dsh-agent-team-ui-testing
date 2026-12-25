"""Composite clay keeping final R7 merged mesh untouched; old R7 body is hidden by
an in-memory transparent shader mask (corner color), so original custom normals stay."""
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--line", choices=["anime", "real"], required=True)
    ap.add_argument("--labels", required=True)
    ap.add_argument("--body-npz", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--neck-z", type=float, default=0.31)
    ap.add_argument("--samples", type=int, default=10)
    ap.add_argument("--engine", choices=["CYCLES", "BLENDER_EEVEE"], default="CYCLES")
    ap.add_argument("--save-blend", default="", help="optional inspection-scene copy; never overwrites source input")
    ap.add_argument("--body-color", default="0.52,0.54,0.57")
    ap.add_argument("--skin-components-npz", default=None,
                    help="optional connected-component map of label0; hides only true body main shell below neck")
    ap.add_argument("--hide-skin-roots", default="", help="comma-separated label0 component roots to hide below neck")
    ap.add_argument("--hide-skin-bits", action="store_true", help="also hide label0 fragments in hand and below-skirt skin regions")
    ap.add_argument("--hide-lower-tights", action="store_true", help="hide label2 garment geometry below the skirt hem (stocking layer)")
    ap.add_argument("--hide-fingertip-garment", action="store_true", help="hide tiny label2 accessory/glove fragments in the fingertip zone")
    ap.add_argument("--extra-patch-npz", default="", help="optional rebuilt garment patch triangulated mesh (vertices, triangles) in R7 clay")
    ap.add_argument("--views", default="front,three_quarter,side,back")
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    src = next(o for o in bpy.data.objects if o.type == "MESH"); me = src.data
    t0 = time.monotonic(); nf = len(me.polygons); nv = len(me.vertices)
    labels = np.load(args.labels)["labels"]
    if len(labels) != nf:
        raise RuntimeError(f"labels {len(labels)} != faces {nf}")
    co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    mw = np.array(src.matrix_world, dtype=np.float64)
    coords = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
    starts = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
    totals = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_total", totals)
    if not np.all(totals == 3):
        raise RuntimeError("expected triangular final merged reference")
    tris = loops[starts[:, None] + np.arange(3)[None, :]]
    zc = coords[tris][:, :, 2].mean(axis=1)
    label0_mask = labels == 0
    if args.skin_components_npz:
        sc = np.load(args.skin_components_npz)
        sel = sc["selectedFaces"]; fr = sc["faceRoots"]
        if len(sel) != int(label0_mask.sum()):
            raise RuntimeError("component map does not match label0 face count")
        vals, cnts = np.unique(fr, return_counts=True)
        main_root = vals[np.argmax(cnts)]
        full_root = np.full(nf, -1, dtype=np.int64)
        full_root[sel] = fr
        if args.hide_skin_roots:
            roots_to_hide = np.array([int(x) for x in args.hide_skin_roots.split(",") if x], dtype=np.int64)
            hide_mask = np.isin(full_root, roots_to_hide) & (zc < args.neck_z)
            print("HIDE_SKIN_ROOTS", roots_to_hide.tolist(), "faces", int(hide_mask.sum()), flush=True)
        else:
            hide_mask = (full_root == main_root) & (zc < args.neck_z)
            print("HIDE_MAIN_SKIN_ROOT", int(main_root), "faces", int(hide_mask.sum()), flush=True)
    else:
        hide_mask = label0_mask & (zc < args.neck_z)
    if args.hide_skin_bits:
        yc = coords[tris][:, :, 1].mean(axis=1)
        extra = label0_mask & (zc < args.neck_z) & (((np.abs(yc) > 0.12) & (zc < 0.08)) | (zc < -0.07) | ((np.abs(yc) < 0.045) & (zc < -0.03)))
        n_extra = int((extra & ~hide_mask).sum())
        hide_mask = hide_mask | extra
        print("HIDE_SKIN_BITS_EXTRA", n_extra, flush=True)
    if args.hide_lower_tights:
        yc = coords[tris][:, :, 1].mean(axis=1)
        extra = (labels == 2) & ((zc < -0.07) | ((np.abs(yc) < 0.03) & (zc < -0.035)))
        n_extra = int((extra & ~hide_mask).sum())
        hide_mask = hide_mask | extra
        print("HIDE_LOWER_TIGHTS", n_extra, flush=True)
    if args.hide_fingertip_garment:
        yc = coords[tris][:, :, 1].mean(axis=1)
        extra = (labels == 2) & (np.abs(yc) > 0.14) & (zc < 0.02)
        n_extra = int((extra & ~hide_mask).sum())
        hide_mask = hide_mask | extra
        print("HIDE_FINGERTIP_GARMENT", n_extra, flush=True)
    hide = hide_mask.astype(np.float32)
    # Two material slots: 0 = simple opaque clay (all kept faces), 1 = pure
    # transparent (old R7 body below neck). Avoid mixing transparency into the
    # visible clay material: only material_index is changed; topology and
    # custom normals remain untouched.
    clay = bpy.data.materials.new(f"GNMaskClay_{args.line}"); clay.use_nodes = True
    bsdf = next(n for n in clay.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (0.52, 0.54, 0.57, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.62
    transmat = bpy.data.materials.new("HideOldR7Body"); transmat.use_nodes = True
    tnt = transmat.node_tree
    for n in list(tnt.nodes):
        if n.type != "OUTPUT_MATERIAL":
            tnt.nodes.remove(n)
    tout = next(n for n in tnt.nodes if n.type == "OUTPUT_MATERIAL")
    tmptrans = tnt.nodes.new("ShaderNodeBsdfTransparent")
    tnt.links.new(tmptrans.outputs[0], tout.inputs["Surface"])
    if not me.materials:
        me.materials.append(clay); me.materials.append(transmat)
    else:
        me.materials[0] = clay
        if len(me.materials) < 2:
            me.materials.append(transmat)
        else:
            me.materials[1] = transmat
            for i in range(2, len(me.materials)):
                me.materials[i] = clay
    idx = np.zeros(nf, dtype=np.int32)
    idx[hide > 0.5] = 1
    me.polygons.foreach_set("material_index", idx)
    me.update()
    # Add fitted Kanade trunk without head.
    d = np.load(args.body_npz); bv = d["vertices"].astype(np.float32); bt = d["triangles"].astype(np.int32)
    bm = bpy.data.meshes.new("KanadeFittedBodyMesh")
    bm.vertices.add(len(bv)); bm.vertices.foreach_set("co", bv.ravel())
    bm.loops.add(len(bt) * 3); bm.loops.foreach_set("vertex_index", bt.ravel())
    bm.polygons.add(len(bt)); bm.polygons.foreach_set("loop_start", (np.arange(len(bt), dtype=np.int32) * 3))
    bm.polygons.foreach_set("loop_total", np.full(len(bt), 3, dtype=np.int32)); bm.update(calc_edges=True)
    r7clay = clay
    clay = bpy.data.materials.new("BodyClay"); clay.use_nodes = True
    cb = next(n for n in clay.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    rgb = tuple(float(x) for x in args.body_color.split(","))
    cb.inputs["Base Color"].default_value = (rgb[0], rgb[1], rgb[2], 1.0); cb.inputs["Roughness"].default_value = 0.62
    bm.materials.append(clay)
    for p in bm.polygons: p.use_smooth = True
    bo = bpy.data.objects.new("KanadeFittedBody", bm); scene.collection.objects.link(bo)
    if args.extra_patch_npz:
        pd = np.load(args.extra_patch_npz); pv = pd["vertices"].astype(np.float32); pt = pd["triangles"].astype(np.int32)
        pm = bpy.data.meshes.new("RebuiltGarmentPatchMesh")
        pm.vertices.add(len(pv)); pm.vertices.foreach_set("co", pv.ravel())
        pm.loops.add(len(pt) * 3); pm.loops.foreach_set("vertex_index", pt.ravel())
        pm.polygons.add(len(pt)); pm.polygons.foreach_set("loop_start", (np.arange(len(pt), dtype=np.int32) * 3))
        pm.polygons.foreach_set("loop_total", np.full(len(pt), 3, dtype=np.int32)); pm.update(calc_edges=True)
        pm.materials.append(r7clay)
        for p in pm.polygons: p.use_smooth = True
        po = bpy.data.objects.new("RebuiltGarmentPatch", pm); scene.collection.objects.link(po)
    # Render setup.
    lo, hi = np.array(BOUNDS[args.line][0]), np.array(BOUNDS[args.line][1]); c = (lo + hi) * 0.5; span = hi - lo
    scene.render.engine = args.engine
    if args.engine == "CYCLES":
        scene.cycles.device = "CPU"; scene.cycles.samples = args.samples; scene.cycles.use_denoising = True
    else:
        scene.eevee.taa_render_samples = args.samples
    scene.render.image_settings.file_format = "PNG"; scene.render.image_settings.color_mode = "RGB"
    scene.view_settings.view_transform = "AgX"; scene.render.resolution_x, scene.render.resolution_y = 900, 1100
    world = bpy.data.worlds[0] if bpy.data.worlds else bpy.data.worlds.new("W"); scene.world = world; world.use_nodes = True
    bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None) or world.node_tree.nodes.new("ShaderNodeBackground")
    bg.inputs[0].default_value = (0.055, 0.065, 0.08, 1.0); bg.inputs[1].default_value = 0.55
    r = float(span[2])
    add_area("mkey", (c[0]+1.8*r, c[1]+1.0*r, c[2]+1.7*r), c, 150*r*r, 1.9*r, (1.0,0.97,0.93))
    add_area("mfill", (c[0]+1.8*r, c[1]-1.4*r, c[2]+0.8*r), c, 75*r*r, 2.2*r, (0.88,0.92,1.0))
    add_area("mrim", (c[0]-1.5*r, c[1]+0.2*r, c[2]+1.4*r), c, 95*r*r, 1.8*r, (0.95,0.97,1.0))
    cd = bpy.data.cameras.new("FitCam"); cd.type = "ORTHO"; cam = bpy.data.objects.new("FitCam", cd); scene.collection.objects.link(cam); scene.camera = cam
    scale = max(span[2]*1.08/(1100/900), span[1]*1.12)
    views = {"front": (c+np.array([3.0,0,0]), c), "back": (c+np.array([-3.0,0,0]), c),
             "side": (c+np.array([0,-3.0,0]), c), "three_quarter": (c+np.array([2.2,1.7,0.18]), c)}
    reports = []
    for name in args.views.split(","):
        cam.location, at = views[name]; look_at(cam, at); cd.ortho_scale = float(scale if name != "three_quarter" else scale*1.08)
        scene.render.filepath = str(out / f"maskfit_{args.line}_{name}.png")
        t1 = time.monotonic(); bpy.ops.render.render(write_still=True)
        reports.append({"view": name, "path": scene.render.filepath, "seconds": time.monotonic()-t1})
        print("MASK_FIT_RENDERED", args.line, name, reports[-1]["seconds"], flush=True)
    (out / f"maskfit_{args.line}_report.json").write_text(json.dumps({
        "source": bpy.data.filepath, "sourceHasCustomNormals": bool(me.has_custom_normals),
        "labels": args.labels, "neckZ": args.neck_z, "hiddenOldBodyFaces": int(hide.sum()),
        "bodyNpz": args.body_npz, "engine": "CYCLES_CPU", "samples": args.samples,
        "reports": reports, "seconds": time.monotonic()-t0}, indent=2, ensure_ascii=True), encoding="utf-8")
    if args.save_blend:
        save_path = Path(args.save_blend); save_path.parent.mkdir(parents=True, exist_ok=True)
        if save_path.exists():
            raise RuntimeError(f"refusing to overwrite existing inspection blend: {save_path}")
        bpy.ops.wm.save_as_mainfile(filepath=str(save_path), check_existing=False, compress=False)
        print("MASK_FIT_SAVED", str(save_path), flush=True)


if __name__ == "__main__":
    main()
