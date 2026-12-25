"""R7-02: is each part actually reaching the render?

The hide test in r7_02_verify.py reported "no change inside the part's own mask" for
several parts. Either the part is not rendered at all (render-side problem) or the mask
/ comparison is wrong. This settles it with pixels, not inference: render an empty
scene, then render exactly one object at a time, and measure how much ink that object
puts on the canvas.

Also renders the two isolating configurations needed to attribute the check-B delta:
  * SKIN only            (the rebuilt continuous skin, caps included)
  * parts only           (SKIN hidden)
each compared against the frozen pre-split baseline of 'front'.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_visibility.py -- \
      --split-blend <split.blend> --out <evidence dir> --run <run dir> [--view front]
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
    d = {"view": "front"}
    i = 0
    while i < len(a):
        if a[i].startswith("--"):
            d[a[i][2:].replace("-", "_")] = a[i + 1]
            i += 2
        else:
            i += 1
    return d


def ink(img, empty):
    d = np.abs(img.astype(np.float64) - empty.astype(np.float64)).mean(axis=2)
    return {"ink_frac": round(float((d > 1.0 / 255).mean()), 8),
            "ink_px": int((d > 1.0 / 255).sum()),
            "mae_vs_empty": round(float(d.mean()), 8)}


def stats(img):
    """Absolute image content, so 'the frame is empty' is measured, not assumed."""
    return {"mean": round(float(img.mean()), 8),
            "p99": round(float(np.percentile(img, 99)), 8),
            "frac_bg": round(float((img == img[0, 0]).all(axis=2).mean()), 8)}


def main():
    A = args()
    out, run, view = A["out"], A["run"], A["view"]
    with open(os.path.join(out, "r7_02_freeze.json"), encoding="utf-8") as f:
        frz = json.load(f)

    L.open_blend(A["split_blend"])
    sc = bpy.context.scene
    meshes = [o for o in sc.objects if o.type == "MESH"]
    for e in L.RIG["engine_fallback"]:
        try:
            sc.render.engine = e
            break
        except Exception:
            continue
    sc.render.resolution_x = sc.render.resolution_y = int(frz["resolution"])
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = bool(frz["film_transparent"])
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.view_settings.view_transform = frz["view_transform"]
    try:
        sc.eevee.taa_render_samples = int(frz["samples"])
    except Exception:
        pass
    if sc.world is None:
        sc.world = bpy.data.worlds.new("W")
    sc.world.use_nodes = True
    sc.world.node_tree.nodes["Background"].inputs[0].default_value = tuple(frz["world_color"])
    from mathutils import Vector
    for lg in frz["lights"]:
        ld = bpy.data.lights.new("L." + lg["role"], "AREA")
        ld.energy, ld.size = float(lg["energy"]), float(lg["size"])
        o = bpy.data.objects.new("L." + lg["role"], ld)
        sc.collection.objects.link(o)
        o.location = Vector(lg["location"])
        L.look_at(o, Vector(frz["camera_center"]))
    cd = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = frz["camera_type"]
    cd.ortho_scale = float(frz["ortho_scale"])
    cd.clip_start, cd.clip_end = 0.005, 100.0
    L.aim_camera(view, frz["camera_center"])

    def set_visible(names):
        for o in meshes:
            o.hide_render = o.name not in names
        bpy.context.view_layer.update()

    rec = {"schema": "r7_02_visibility.v1", "view": view,
           "split_blend": A["split_blend"], "objects": {},
           "isolating_configs": {}}

    set_visible(set())
    p_empty = L.render_to(os.path.join(run, "visibility", "empty.png"))
    empty = L.load_png(p_empty)
    rec["empty_render"] = p_empty
    rec["empty_stats"] = stats(empty)

    for o in meshes:
        set_visible({o.name})
        p = L.render_to(os.path.join(run, "visibility", "%s_only.png" % o.name))
        img = L.load_png(p)
        rec["objects"][o.name] = dict(ink(img, empty), stats=stats(img), render=p,
                                      faces=len(o.data.polygons),
                                      is_rendered=None)
        rec["objects"][o.name]["is_rendered"] = bool(
            rec["objects"][o.name]["ink_frac"] > 1e-4)

    base = L.load_png(frz["repeatability"][view]["render_paths"][0])
    thr = frz["repeatability"][view]["threshold_mae"]
    masks = np.load(os.path.join(out, "r7_02_exclusion_masks.npz"))
    keep = ~masks[view]
    for label, names in (("skin_only", {"SKIN"}),
                         ("parts_only", {o.name for o in meshes} - {"SKIN"}),
                         ("all", {o.name for o in meshes})):
        set_visible(names)
        p = L.render_to(os.path.join(run, "visibility", "%s.png" % label))
        img = L.load_png(p)
        rec["isolating_configs"][label] = {
            "render": p,
            "vs_baseline_full": L.diff_metrics(base, img),
            "vs_baseline_nonmodified": L.diff_metrics(base, img, mask=keep),
            "ink_vs_empty": ink(img, empty),
            "stats": stats(img),
            "threshold_mae": thr,
        }
        rec["isolating_configs"][label]["nonmodified_pass"] = bool(
            rec["isolating_configs"][label]["vs_baseline_nonmodified"]["mae"] <= thr)

    # how much of the whole model's ink each object / configuration accounts for
    full_px = max(rec["isolating_configs"]["all"]["ink_vs_empty"]["ink_px"], 1)
    for k, v in rec["objects"].items():
        v["ink_share_of_full"] = round(v["ink_px"] / full_px, 6)
    for k, v in rec["isolating_configs"].items():
        v["ink_share_of_full"] = round(v["ink_vs_empty"]["ink_px"] / full_px, 6)

    with open(os.path.join(out, "r7_02_visibility.json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, default=float)
    L.log("VISIBILITY_OK", {k: (v["ink_frac"], v["is_rendered"])
                            for k, v in rec["objects"].items()})
    sys.stdout.flush()
    os._exit(0)


main()
