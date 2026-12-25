"""Material-ID pass for the R7-04 O-05 collar band.

The O-05 ray-cast probe says 82 % of the collar-band pixels are front-most on
material slot 0 faces whose base-colour texel is bright white, yet those pixels
render as dark red-brown (79,22,11). Texel sampling and camera reconstruction are
both verified (camera-validation.json: max abs diff 4/255), so the remaining
ambiguity is WHICH material actually owns those pixels.

This settles it without arguing about UVs: replace every material slot with a
flat EMISSION colour (slot 0 = pure red, slot 1 = pure green, everything else =
blue), render the same camera, and read the band pixels. Emission removes
lighting/ORM/normal-map from the result, so the pixel colour IS the material id.

Output also reports the same probe for the neighbouring rows (neck skin above,
dress below) as controls, so a mis-identified band cannot silently pass.

Usage:
  blender -b --factory-startup --python-exit-code 1 \
      --python tests/acceptance/v9/r7/r7_04_probe_material_id.py -- \
      --root <repo> --blend <merged.blend> --manifest <manifest.json> \
      --image <anime_neck_closeup_tex.png> --out <json> --render-out <png>
"""
import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

SLOT_COLOURS = [(1.0, 0.0, 0.0, 1.0), (0.0, 1.0, 0.0, 1.0), (0.0, 0.0, 1.0, 1.0)]


def load_rgb255(path):
    img = bpy.data.images.load(str(path), check_existing=False)
    w, h = int(img.size[0]), int(img.size[1])
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return (buf.reshape(h, w, 4)[::-1, :, :3] * 255.0).astype(np.int16), (w, h)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--blend", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--image", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--render-out", required=True)
    ap.add_argument("--view", default="neck_closeup")
    ap.add_argument("--box", default="180,650,860,800",
                    help="x0,y0,x1,y1 search box for the band, review-image px")
    opt = ap.parse_args(argv)

    root = Path(opt.root).resolve()

    def abspath(p):
        q = Path(p)
        return q.resolve() if q.is_absolute() else (root / q).resolve()

    man = json.loads(abspath(opt.manifest).read_text(encoding="utf-8"))
    cam_rec = next(c for c in man["cameras"] if c["view"] == opt.view)
    rnd = man["render"]

    bpy.ops.wm.open_mainfile(filepath=str(abspath(opt.blend)),
                             load_ui=False, use_scripts=False)
    scene = bpy.context.scene

    # --- read the band pixels from the review image (band = render fact) ---
    review, _ = load_rgb255(abspath(opt.image))
    x0, y0, x1, y1 = [int(t) for t in opt.box.split(",")]
    sub = review[y0:y1, x0:x1]
    band = ((sub[:, :, 0] >= 60) & (sub[:, :, 0] <= 105)
            & (sub[:, :, 1] >= 10) & (sub[:, :, 1] <= 45)
            & (sub[:, :, 2] <= 35))
    band_ys, band_xs = np.nonzero(band)
    band_ys = band_ys + y0
    band_xs = band_xs + x0

    # --- flat emission per material slot ---------------------------------
    objs = [o for o in scene.objects if o.type == "MESH" and not o.hide_render]
    saved = []
    original_material_names = []
    for ob in objs:
        me = ob.data
        saved.append((me, [m.name if m else None for m in me.materials]))
        if not original_material_names:
            original_material_names = [m.name if m else None for m in me.materials]
        for i in range(len(me.materials)):
            em = bpy.data.materials.new("MATID_%d" % i)
            em.use_nodes = True
            nt = em.node_tree
            for n in list(nt.nodes):
                nt.nodes.remove(n)
            out = nt.nodes.new("ShaderNodeOutputMaterial")
            emit = nt.nodes.new("ShaderNodeEmission")
            emit.inputs[0].default_value = SLOT_COLOURS[i % len(SLOT_COLOURS)]
            emit.inputs[1].default_value = 1.0
            nt.links.new(emit.outputs[0], out.inputs[0])
            me.materials[i] = em

    # --- render settings: match the review capture, but no world lighting ---
    scene.render.engine = rnd["engine"]
    scene.render.resolution_x = int(rnd["resolution"][0])
    scene.render.resolution_y = int(rnd["resolution"][1])
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.use_motion_blur = False
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    for attr, val in (rnd.get("samples_applied") or {}).items():
        ee = getattr(scene, "eevee", None)
        if ee is not None and hasattr(ee, attr):
            setattr(ee, attr, val)
    if scene.world is not None and scene.world.use_nodes:
        bg = scene.world.node_tree.nodes.get("Background")
        if bg is not None:
            bg.inputs[0].default_value = (0.0, 0.0, 0.0, 1.0)
            bg.inputs[1].default_value = 0.0
    for o in [x for x in scene.objects if x.type == "LIGHT"]:
        bpy.data.objects.remove(o, do_unlink=True)

    cam = scene.camera
    if cam is None:
        cam = bpy.data.objects.new("ProbeCam", bpy.data.cameras.new("ProbeCam"))
        scene.collection.objects.link(cam)
        scene.camera = cam
    cam.data.type = "PERSP"
    cam.data.sensor_fit = cam_rec["sensor_fit"]
    cam.data.sensor_width = cam_rec["sensor_width_mm"]
    cam.data.clip_start = cam_rec["clip_start"]
    cam.data.clip_end = cam_rec["clip_end"]
    cam.data.lens = cam_rec["lens_mm"]
    cam.location = Vector(cam_rec["location"])
    cam.rotation_euler = (Vector(cam_rec["target"]) - cam.location)\
        .to_track_quat("-Z", "Y").to_euler()

    out_png = abspath(opt.render_out)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(out_png)
    bpy.ops.render.render(write_still=True)

    # --- decode: which slot owns each band pixel --------------------------
    matid, _ = load_rgb255(out_png)

    def classify(px_rgb):
        r, g, b = int(px_rgb[0]), int(px_rgb[1]), int(px_rgb[2])
        if r > 100 and g < 80 and b < 80:
            return 0
        if g > 100 and r < 80 and b < 80:
            return 1
        if b > 100 and r < 80 and g < 80:
            return 2
        return None

    counts = {}
    unclassified = 0
    for x, y in zip(band_xs, band_ys):
        s = classify(matid[y, x])
        if s is None:
            unclassified += 1
        else:
            counts[s] = counts.get(s, 0) + 1

    # controls: rows above (neck skin) and below (dress) the band
    def slot_histogram(yy):
        h = {}
        unk = 0
        for x in range(x0, x1):
            s = classify(matid[yy, x])
            if s is None:
                unk += 1
            else:
                h[s] = h.get(s, 0) + 1
        return {"row": yy, "bySlot": h, "unclassified": unk}

    total = len(band_xs)
    rec = {
        "schema": "r7-04-material-id/v1",
        "taskId": "R7-04",
        "blend": str(abspath(opt.blend)),
        "reviewImage": str(abspath(opt.image)),
        "materialIdRender": str(out_png),
        "view": opt.view,
        "slotColours": {"0": "pure red", "1": "pure green", "2": "pure blue"},
        "materialNames": original_material_names,
        "bandPixels": int(total),
        "bandBySlot": counts,
        "bandUnclassified": unclassified,
        "bandFracBySlot": {str(k): round(v / total, 4) for k, v in counts.items()} if total else {},
        "controlRows": [slot_histogram(y) for y in (660, 675, 690, 830, 850)],
        "verdict": None,
        "meaning": None,
    }
    dom = max(counts, key=counts.get) if counts else None
    rec["dominantSlot"] = dom
    if dom is not None and total:
        frac = counts[dom] / total
        rec["verdict"] = "band_owned_by_slot_%d" % dom
        rec["meaning"] = (
            "%.1f %% of the %d dark collar-band pixels are rendered by material "
            "slot %d geometry (slot %d = %.1f %%). Emission-only shading, so this "
            "is a pure material-ownership read: the band is drawn by slot %d faces."
            % (100.0 * frac, total, dom, dom, 100.0 * frac, dom))

    outp = abspath(opt.out)
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("[matid] wrote %s" % outp)
    print("[matid] band=%d bySlot=%r unclassified=%d"
          % (total, counts, unclassified))
    sys.stdout.flush()
    import os
    os._exit(0)


if __name__ == "__main__":
    main()
