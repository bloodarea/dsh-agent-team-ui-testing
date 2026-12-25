"""Unlit base-colour pass for the R7-04 O-05 collar band.

Splits the two remaining explanations for the dark collar band, which the plain
tex render cannot distinguish:

  * TEXTURE  - the faces there sample a dark texel, or
  * SHADING  - the faces sample a bright texel but are in shadow / back-facing.

Method: replace each material's surface with an EMISSION shader fed by exactly
the same Base Color texture and UV map the Principled BSDF used. Lighting,
shadow, ORM and normal maps drop out, so the rendered pixel IS the base colour
the material assigns at that point. Render the same camera and compare the band
pixels against the review image.

  band dark in unlit pass  -> texture/UV fact
  band gone in unlit pass  -> shading fact (shadow / back-face)

Usage:
  blender -b --factory-startup --python-exit-code 1 \
      --python tests/acceptance/v9/r7/r7_04_probe_unlit.py -- \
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


def load_rgb255(path):
    img = bpy.data.images.load(str(path), check_existing=False)
    w, h = int(img.size[0]), int(img.size[1])
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    # 8-bit sRGB PNG -> pixels are byte/255 (measured)
    return (buf.reshape(h, w, 4)[::-1, :, :3] * 255.0).astype(np.int16), (w, h)


def base_color_image(mat):
    if mat is None or not mat.use_nodes:
        return None
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        return None
    sock = bsdf.inputs.get("Base Color")
    if sock is None or not sock.is_linked:
        return None
    node = sock.links[0].from_node
    seen = set()
    while node is not None and id(node) not in seen:
        seen.add(id(node))
        if node.type == "TEX_IMAGE" and node.image is not None:
            return node.image
        nxt = None
        for inp in node.inputs:
            if inp.is_linked:
                nxt = inp.links[0].from_node
                break
        node = nxt
    return None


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
    ap.add_argument("--box", default="180,650,860,800")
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

    # band pixels, defined by the review render
    review, _ = load_rgb255(abspath(opt.image))
    x0, y0, x1, y1 = [int(t) for t in opt.box.split(",")]
    sub = review[y0:y1, x0:x1]
    band = ((sub[:, :, 0] >= 60) & (sub[:, :, 0] <= 105)
            & (sub[:, :, 1] >= 10) & (sub[:, :, 1] <= 45)
            & (sub[:, :, 2] <= 35))
    bys, bxs = np.nonzero(band)
    bys += y0
    bxs += x0

    # --- rebuild materials as emission of their own base-colour texture ----
    objs = [o for o in scene.objects if o.type == "MESH" and not o.hide_render]
    made = []
    for ob in objs:
        me = ob.data
        for i, mat in enumerate(me.materials):
            img = base_color_image(mat)
            em = bpy.data.materials.new("UNLIT_%s_%d" % (ob.name, i))
            em.use_nodes = True
            nt = em.node_tree
            for n in list(nt.nodes):
                nt.nodes.remove(n)
            out = nt.nodes.new("ShaderNodeOutputMaterial")
            emit = nt.nodes.new("ShaderNodeEmission")
            emit.inputs[1].default_value = 1.0
            if img is not None:
                tex = nt.nodes.new("ShaderNodeTexImage")
                tex.image = img
                uvn = nt.nodes.new("ShaderNodeUVMap")
                uvn.uv_map = me.uv_layers.active.name if me.uv_layers.active else "UVMap"
                nt.links.new(uvn.outputs[0], tex.inputs[0])
                nt.links.new(tex.outputs[0], emit.inputs[0])
            else:
                emit.inputs[0].default_value = (1.0, 0.0, 1.0, 1.0)  # magenta = no texture
            nt.links.new(emit.outputs[0], out.inputs[0])
            me.materials[i] = em
            made.append({"object": ob.name, "slot": i,
                         "sourceMaterial": mat.name if mat else None,
                         "baseColorImage": img.name if img is not None else None})

    # --- render settings: identical camera, Standard view transform -------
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

    unlit, _ = load_rgb255(out_png)
    ub = unlit[bys, bxs]
    rb = review[bys, bxs]

    # Luminance, not min-channel. Min-channel is the wrong darkness test here:
    # the character's hair is saturated orange (198,63,28), whose min channel is
    # 28 - "dark" by that rule even though it is a bright colour. Using min
    # channel silently classifies all hair as dark and makes the band look like
    # a texture fact even when it is shading. Rec.709 luma is what actually
    # tracks perceived brightness.
    def luma(rgb):
        r = rgb[:, 0].astype(float)
        g = rgb[:, 1].astype(float)
        b = rgb[:, 2].astype(float)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    luma_unlit = luma(ub)
    luma_review = luma(rb)
    unlit_min = ub.min(axis=1)
    dark_unlit = unlit_min < 90

    # The question the probe must answer: is the band dark because the material
    # ASSIGNS a dark colour there (texture/UV), or because shading multiplies a
    # bright colour down (lighting)? Compare base-colour luma (unlit) against
    # rendered luma (review) on the same pixels.
    ratio = (luma_unlit + 1e-6) / (luma_review + 1e-6)
    median_ratio = float(np.median(ratio))
    frac_unlit_substantially_brighter = float((ratio > 1.8).mean())

    # controls: the white frill just below the band must stay bright unlit
    ctrl_box = (slice(800, 860), slice(260, 820))
    uc = unlit[ctrl_box]
    rec = {
        "schema": "r7-04-unlit/v1",
        "taskId": "R7-04",
        "blend": str(abspath(opt.blend)),
        "reviewImage": str(abspath(opt.image)),
        "unlitRender": str(out_png),
        "view": opt.view,
        "materialsRebuilt": made,
        "bandPixels": int(len(bys)),
        "bandUnlitMedianSrgb255": [round(float(x), 1) for x in np.median(ub, axis=0)],
        "bandReviewMedianSrgb255": [round(float(x), 1) for x in np.median(rb, axis=0)],
        "bandUnlitMinChannelP50": round(float(np.percentile(unlit_min, 50)), 1),
        "bandUnlitMinChannelP90": round(float(np.percentile(unlit_min, 90)), 1),
        "fracBandStillDarkUnlitMinChannel": round(float(dark_unlit.mean()), 4),
        "minChannelCaveat": (
            "min-channel < 90 on a saturated orange (198,63,28) reports 'dark' "
            "although the colour is bright; use the luma ratio below instead"),
        "bandUnlitLumaP50": round(float(np.percentile(luma_unlit, 50)), 1),
        "bandReviewLumaP50": round(float(np.percentile(luma_review, 50)), 1),
        "unlitOverReviewLumaMedianRatio": round(median_ratio, 3),
        "fracBandUnlitGt1_8xReviewLuma": round(frac_unlit_substantially_brighter, 4),
        "controlWhiteFrillUnlitMedianSrgb255": [
            round(float(x), 1) for x in np.median(uc.reshape(-1, 3), axis=0)],
        "verdict": None,
        "meaning": None,
    }

    if median_ratio > 1.8:
        rec["verdict"] = "band_is_shading_not_dark_texel"
        rec["meaning"] = (
            "Lighting removed (pure emission of the same base-colour texture), the "
            "band pixels come out %.2fx brighter than they render (unlit luma %.1f "
            "vs review %.1f; median sRGB %r vs %r). The material therefore assigns "
            "a BRIGHT colour there and the dark red-brown is produced by shading. "
            "This REFUTES the v2 record's explanation that these faces sample a "
            "dark texel."
            % (median_ratio,
               rec["bandUnlitLumaP50"], rec["bandReviewLumaP50"],
               rec["bandUnlitMedianSrgb255"], rec["bandReviewMedianSrgb255"]))
    else:
        rec["verdict"] = "band_is_dark_texel"
        rec["meaning"] = (
            "Removing lighting barely brightens the band (luma ratio %.2f, unlit "
            "%r vs review %r), so the material really does assign a dark colour "
            "there - consistent with a texture/UV cause."
            % (median_ratio, rec["bandUnlitMedianSrgb255"],
               rec["bandReviewMedianSrgb255"]))

    outp = abspath(opt.out)
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("[unlit] wrote %s" % outp)
    print("[unlit] verdict=%s fracStillDark=%r medianUnlit=%r"
          % (rec["verdict"], f, rec["bandUnlitMedianSrgb255"]))
    sys.stdout.flush()
    import os
    os._exit(0)


if __name__ == "__main__":
    main()
