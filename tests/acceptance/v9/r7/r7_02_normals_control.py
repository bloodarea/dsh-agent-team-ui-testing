"""R7-02: attribute the split-vs-baseline appearance delta to custom split normals.

The merged working copy ships custom split normals. Rebuilding its faces into new
meshes cannot carry them (`Mesh.normals_split_custom_set()` access-violates Blender
5.3 at 10-24 M loops), so the split copy shades with automatic normals. That makes
check B fail for a *known, attributable* reason rather than an unknown one.

This control renders the SOURCE working copy with its custom normals cleared, in the
same frozen rig, and compares it against the split renders. If the two agree to the
frozen threshold, the split itself is appearance-neutral and the whole residual delta
belongs to the normals step.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_normals_control.py -- \
      --src-blend <merged.blend> --split-blend <split.blend> \
      --out <evidence dir> --run <run dir> [--views front,side,threequarter,back]
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bpy
import numpy as np

import r7_02_lib as L


def args():
    a = sys.argv[sys.argv.index("--") + 1:]
    d = {}
    i = 0
    while i < len(a):
        if a[i].startswith("--"):
            d[a[i][2:].replace("-", "_")] = a[i + 1]
            i += 2
        else:
            i += 1
    return d


def apply_frozen_rig(rec):
    sc = bpy.context.scene
    for e in L.RIG["engine_fallback"]:
        try:
            sc.render.engine = e
            break
        except Exception:
            continue
    sc.render.resolution_x = sc.render.resolution_y = int(rec["resolution"])
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = bool(rec["film_transparent"])
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.view_settings.view_transform = rec["view_transform"]
    try:
        sc.eevee.taa_render_samples = int(rec["samples"])
    except Exception:
        pass
    sc.frame_set(1)
    if sc.world is None:
        sc.world = bpy.data.worlds.new("W")
    sc.world.use_nodes = True
    sc.world.node_tree.nodes["Background"].inputs[0].default_value = tuple(rec["world_color"])
    from mathutils import Vector
    for lg in rec["lights"]:
        ld = bpy.data.lights.new("L." + lg["role"], "AREA")
        ld.energy, ld.size = float(lg["energy"]), float(lg["size"])
        o = bpy.data.objects.new("L." + lg["role"], ld)
        sc.collection.objects.link(o)
        o.location = Vector(lg["location"])
        L.look_at(o, Vector(rec["camera_center"]))
    cd = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = rec["camera_type"]
    cd.ortho_scale = float(rec["ortho_scale"])
    cd.clip_start, cd.clip_end = 0.005, 100.0
    return cam


def main():
    A = args()
    out, run = A["out"], A["run"]
    views = A.get("views", "front,side,threequarter,back").split(",")
    with open(os.path.join(out, "r7_02_freeze.json"), encoding="utf-8") as f:
        frz = json.load(f)

    L.open_blend(A["src_blend"])
    ob = L.mesh_object()[0]
    had = bool(ob.data.has_custom_normals)
    cleared = False
    note = ""
    try:
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        bpy.ops.mesh.customdata_custom_splitnormals_clear()
        cleared = not bool(ob.data.has_custom_normals)
    except Exception as ex:
        note = "%s: %s" % (type(ex).__name__, ex)

    cam = apply_frozen_rig(frz)
    rec = {"schema": "r7_02_normals_control.v1",
           "src_blend": A["src_blend"], "src_sha256": L.fsha(A["src_blend"]),
           "split_blend": A["split_blend"],
           "source_had_custom_normals": had, "cleared": cleared, "clear_note": note,
           "views": {},
           "purpose": ("isolate the custom-split-normals contribution: source copy "
                       "with custom normals cleared vs the split copy, same frozen rig")}
    for v in views:
        L.aim_camera(v, frz["camera_center"])
        p = L.render_to(os.path.join(run, "normals_control", "%s_src_noCN.png" % v))
        a = L.load_png(p)
        sp = os.path.abspath(os.path.join(run, "verify", "%s_split.png" % v))
        if not os.path.exists(sp):
            rec["views"][v] = {"status": "missing split render", "path": sp}
            continue
        b = L.load_png(sp)
        masks = np.load(os.path.join(out, "r7_02_exclusion_masks.npz"))
        keep = ~masks[v]
        rec["views"][v] = {
            "src_no_custom_normals": p, "split_render": sp,
            "full": L.diff_metrics(a, b),
            "nonmodified": L.diff_metrics(a, b, mask=keep),
            "threshold_mae": frz["repeatability"][v]["threshold_mae"],
        }
        rec["views"][v]["pass"] = bool(
            rec["views"][v]["nonmodified"]["mae"]
            <= frz["repeatability"][v]["threshold_mae"])
    with open(os.path.join(out, "r7_02_normals_control.json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, default=float)
    L.log("NORMALS_CONTROL_OK", {k: (round(v.get("nonmodified", {}).get("mae", -1), 6)
                                    if "nonmodified" in v else v.get("status"))
                                for k, v in rec["views"].items()})
    sys.stdout.flush()
    os._exit(0)


main()
