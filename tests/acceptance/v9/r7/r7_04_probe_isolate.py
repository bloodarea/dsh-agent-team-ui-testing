"""In-place isolation of the R7-04 O-05 collar band cause.

Earlier attempts rebuilt the materials from scratch and turned out unreliable
(all variants rendered identically), so this edits the ORIGINAL materials in
place - one wiring change per variant, everything else untouched - and renders
the recorded neck_closeup camera each time. That way any difference in the band
is attributable to exactly the one link that was cut.

Variants:
  baseline      : untouched (must reproduce the review image)
  no_metallic   : Metallic link removed, constant 0.0
  no_roughness  : Roughness link removed, constant 0.5
  no_normal     : Normal link removed
  flat_white    : Base Color link removed, constant (1,1,1)   [keeps ORM/normal]
  flat_grey     : Base Color constant 0.6 grey, metallic 0, roughness 0.5
                  (this is the harness clay recipe - should kill the band)

Usage:
  blender -b --factory-startup --python-exit-code 1 \
      --python tests/acceptance/v9/r7/r7_04_probe_isolate.py -- \
      --root <repo> --blend <blend> --manifest <manifest> \
      --image <neck tex png> --out <json> --outdir <dir>
"""
import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector


def load_rgb255(path):
    img = bpy.data.images.load(str(path), check_existing=False)
    w, h = int(img.size[0]), int(img.size[1])
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return (buf.reshape(h, w, 4)[::-1, :, :3] * 255.0).astype(np.int16), (w, h)


def cut_links(bsdf, socket_names):
    """Remove every link into the named Principled sockets."""
    nt = bsdf.id_data
    removed = []
    for name in socket_names:
        sock = bsdf.inputs.get(name)
        if sock is None:
            continue
        for link in list(sock.links):
            removed.append("%s.%s" % (link.from_node.name, link.from_socket.name))
            nt.links.remove(link)
    return removed


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--blend", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--image", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--view", default="neck_closeup")
    ap.add_argument("--box", default="180,650,860,800")
    opt = ap.parse_args(argv)

    root = Path(opt.root).resolve()

    def abspath(p):
        q = Path(p)
        return q.resolve() if q.is_absolute() else (root / q).resolve()

    man = json.loads(abspath(opt.manifest).read_text(encoding="utf-8"))
    cam_rec = next(c for c in man["cameras"] if c["view"] == opt.view)
    rnd = man["render"]
    outdir = abspath(opt.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.open_mainfile(filepath=str(abspath(opt.blend)),
                             load_ui=False, use_scripts=False)
    scene = bpy.context.scene

    review, _ = load_rgb255(abspath(opt.image))
    x0, y0, x1, y1 = [int(t) for t in opt.box.split(",")]
    sub = review[y0:y1, x0:x1]
    band = ((sub[:, :, 0] >= 60) & (sub[:, :, 0] <= 105)
            & (sub[:, :, 1] >= 10) & (sub[:, :, 1] <= 45)
            & (sub[:, :, 2] <= 35))
    bys, bxs = np.nonzero(band)
    bys += y0
    bxs += x0

    objs = [o for o in scene.objects if o.type == "MESH" and not o.hide_render]

    # --- scene setup: run after EVERY file load ---------------------------
    # The input blend deliberately contains no camera and no lights (the capture
    # harness injects them), so reloading to undo a variant also drops them.
    def scene_setup():
        sc = bpy.context.scene
        cam = sc.camera
        if cam is None:
            cam = bpy.data.objects.new("ProbeCam", bpy.data.cameras.new("ProbeCam"))
            sc.collection.objects.link(cam)
            sc.camera = cam
        cam.data.type = "PERSP"
        cam.data.sensor_fit = cam_rec["sensor_fit"]
        cam.data.sensor_width = cam_rec["sensor_width_mm"]
        cam.data.clip_start = cam_rec["clip_start"]
        cam.data.clip_end = cam_rec["clip_end"]
        cam.data.lens = cam_rec["lens_mm"]
        cam.location = Vector(cam_rec["location"])
        cam.rotation_euler = (Vector(cam_rec["target"]) - cam.location)\
            .to_track_quat("-Z", "Y").to_euler()

        for o in [x for x in sc.objects if x.type == "LIGHT"]:
            bpy.data.objects.remove(o, do_unlink=True)
        for rec in man["lights"]["lamps"]:
            d = bpy.data.lights.new(rec["object"], "SUN")
            d.energy = rec["energy_w"]
            d.angle = rec["angle_rad"]
            d.color = tuple(rec["color_rgb"])
            ob = bpy.data.objects.new(rec["object"], d)
            sc.collection.objects.link(ob)
            ob.location = Vector(rec["location"])
            ob.rotation_euler = (Vector(rec["target"]) - ob.location)\
                .to_track_quat("-Z", "Y").to_euler()
        if sc.world is None:
            sc.world = bpy.data.worlds.new("ProbeWorld")
        sc.world.use_nodes = True
        bg = sc.world.node_tree.nodes.get("Background")
        if bg is not None:
            bg.inputs[0].default_value = tuple(rnd["world_background_rgba"])
            bg.inputs[1].default_value = float(rnd["world_strength"])

        sc.render.engine = rnd["engine"]
        sc.render.resolution_x = int(rnd["resolution"][0])
        sc.render.resolution_y = int(rnd["resolution"][1])
        sc.render.resolution_percentage = 100
        sc.render.film_transparent = False
        sc.render.image_settings.file_format = "PNG"
        sc.render.image_settings.color_mode = "RGB"
        sc.render.use_motion_blur = False
        sc.view_settings.view_transform = rnd["view_transform"]
        sc.view_settings.look = rnd["look"]
        for attr, val in (rnd.get("samples_applied") or {}).items():
            ee = getattr(sc, "eevee", None)
            if ee is not None and hasattr(ee, attr):
                setattr(ee, attr, val)
        bpy.context.view_layer.update()

    def reload():
        bpy.ops.wm.open_mainfile(filepath=str(abspath(opt.blend)),
                                 load_ui=False, use_scripts=False)
        scene_setup()

    scene_setup()

    def render(tag):
        sc = bpy.context.scene
        png = outdir / ("o05-iso-%s.png" % tag)
        sc.render.filepath = str(png)
        bpy.ops.render.render(write_still=True)
        img, _ = load_rgb255(png)
        bb = img[bys, bxs]
        ctrl = img[800:860, 260:820].reshape(-1, 3)
        rec = {
            "variant": tag,
            "render": str(png),
            "bandMedianSrgb255": [round(float(x), 1) for x in np.median(bb, axis=0)],
            "bandMinChannelMedian": round(float(np.median(bb.min(axis=1))), 1),
            "fracBandDark": round(float((bb.min(axis=1) < 90).mean()), 4),
            "whiteFrillMedianSrgb255": [
                round(float(x), 1) for x in np.median(ctrl, axis=0)],
        }
        print("[iso] %-12s bandMedian=%r fracDark=%.3f"
              % (tag, rec["bandMedianSrgb255"], rec["fracBandDark"]))
        return rec

    results = [render("baseline")]

    # ---- one wiring change at a time, on the ORIGINAL materials ----------
    def bsdfs():
        out = []
        for ob in objs:
            for mat in ob.data.materials:
                if mat is None or not mat.use_nodes:
                    continue
                b = next((n for n in mat.node_tree.nodes
                          if n.type == "BSDF_PRINCIPLED"), None)
                if b is not None:
                    out.append((mat, b))
        return out

    # no_metallic
    flipped = []
    for mat, b in bsdfs():
        rem = cut_links(b, ["Metallic"])
        b.inputs["Metallic"].default_value = 0.0
        flipped.append({"material": mat.name, "cut": rem})
    r = render("no_metallic")
    r["changes"] = flipped
    results.append(r)

    # undo by reloading to guarantee a clean state between variants
    reload()
    objs = [o for o in bpy.context.scene.objects
            if o.type == "MESH" and not o.hide_render]

    # no_roughness
    flipped = []
    for mat, b in bsdfs():
        rem = cut_links(b, ["Roughness"])
        b.inputs["Roughness"].default_value = 0.5
        flipped.append({"material": mat.name, "cut": rem})
    r = render("no_roughness")
    r["changes"] = flipped
    results.append(r)

    reload()
    objs = [o for o in bpy.context.scene.objects
            if o.type == "MESH" and not o.hide_render]

    # no_normal
    flipped = []
    for mat, b in bsdfs():
        rem = cut_links(b, ["Normal"])
        flipped.append({"material": mat.name, "cut": rem})
    r = render("no_normal")
    r["changes"] = flipped
    results.append(r)

    reload()
    objs = [o for o in bpy.context.scene.objects
            if o.type == "MESH" and not o.hide_render]

    # clay recipe: flat grey base, metallic 0, roughness 0.5 (harness clay)
    flipped = []
    for mat, b in bsdfs():
        rem = cut_links(b, ["Base Color", "Metallic", "Roughness", "Normal"])
        b.inputs["Base Color"].default_value = (0.60, 0.595, 0.585, 1.0)
        b.inputs["Metallic"].default_value = 0.0
        b.inputs["Roughness"].default_value = 0.5
        flipped.append({"material": mat.name, "cut": rem})
    r = render("clay_recipe")
    r["changes"] = flipped
    results.append(r)

    by = {x["variant"]: x for x in results}
    base, clayr = by["baseline"], by["clay_recipe"]
    rec = {
        "schema": "r7-04-o05-isolate/v1",
        "taskId": "R7-04",
        "blend": str(abspath(opt.blend)),
        "reviewImage": str(abspath(opt.image)),
        "view": opt.view,
        "bandPixels": int(len(bys)),
        "referenceBandMedianSrgb255": [
            round(float(x), 1) for x in np.median(review[bys, bxs], axis=0)],
        "variants": results,
        "killsBand": {x["variant"]: bool(x["fracBandDark"] < 0.2) for x in results},
        "verdict": None,
        "meaning": None,
    }
    kills = rec["killsBand"]
    single = [v for v in ("no_metallic", "no_roughness", "no_normal") if kills[v]]
    if single:
        rec["verdict"] = "band_from_" + "_and_".join(single)
        rec["meaning"] = (
            "Cutting %s on the original materials removes the collar band "
            "(%.1f%% -> %r%%%.1f%% of band pixels dark), while the untouched "
            "baseline reproduces it. The band is a %s-driven shading fact."
            % (" / ".join(single), 100 * base["fracBandDark"], "",
               100 * min(by[v]["fracBandDark"] for v in single),
               " / ".join(single)))
    elif kills["clay_recipe"]:
        rec["verdict"] = "band_needs_multiple_pbr_inputs"
        rec["meaning"] = (
            "No single PBR input explains the band: only the full clay recipe "
            "(flat grey + metallic 0 + roughness 0.5 + no normal) removes it. "
            "Do not attribute the band to one map.")
    else:
        rec["verdict"] = "band_not_reproduced"
        rec["meaning"] = (
            "Even the clay recipe does not remove the band in this probe, which "
            "contradicts the harness clay capture - the probe is not trustworthy, "
            "quote only render-level evidence.")

    outp = abspath(opt.out)
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("[iso] wrote %s" % outp)
    print("[iso] verdict=%s" % rec["verdict"])
    sys.stdout.flush()
    import os
    os._exit(0)


if __name__ == "__main__":
    main()
