"""Validate the R7-04 probe camera: render it and diff against the review image.

The O-05 ray-cast probe rebuilds the capture camera from the manifest so it can
ray-cast "the pixels of the review image". That reconstruction is only useful if
it actually reproduces the review image, so this checks it instead of trusting
it: render the rebuilt camera with the same engine/settings and compare pixel
for pixel against anime_neck_closeup_tex.png.

A mismatch means the ray-cast UV/face attribution in o05-raycast.json must not
be quoted - only the render-level evidence (tex has the band, clay does not).

Usage:
  blender -b --factory-startup --python-exit-code 1 \
      --python tests/acceptance/v9/r7/r7_04_validate_camera.py -- \
      --blend <merged.blend> --manifest <manifest.json> \
      --image <anime_neck_closeup_tex.png> --out <json> [--render-out <png>]
"""
import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector


def load_rgb(path):
    img = bpy.data.images.load(str(Path(path).resolve()), check_existing=False)
    w, h = int(img.size[0]), int(img.size[1])
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    # 8-bit sRGB PNG: pixels are byte/255 (measured, see r7_04_probe_o05.py)
    return (buf.reshape(h, w, 4)[::-1, :, :3] * 255.0).astype(np.int16), (w, h)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--blend", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--image", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--view", default="neck_closeup")
    ap.add_argument("--render-out", default=None)
    ap.add_argument("--root", default=None,
                    help="repo root used to resolve relative paths; Blender's "
                         "own cwd is not the caller's cwd, so relative paths "
                         "must not be resolved against it")
    opt = ap.parse_args(argv)

    root = Path(opt.root).resolve() if opt.root else None

    def abspath(p):
        q = Path(p)
        if q.is_absolute():
            return q.resolve()
        if root is None:
            raise SystemExit("relative path %r needs --root" % p)
        return (root / q).resolve()

    man = json.loads(Path(opt.manifest).read_text(encoding="utf-8"))
    cam_rec = next(c for c in man["cameras"] if c["view"] == opt.view)
    rnd = man["render"]

    bpy.ops.wm.open_mainfile(filepath=str(Path(opt.blend).resolve()),
                             load_ui=False, use_scripts=False)
    scene = bpy.context.scene

    # --- rebuild render settings exactly as recorded ---------------------
    scene.render.engine = rnd["engine"]
    scene.render.resolution_x = int(rnd["resolution"][0])
    scene.render.resolution_y = int(rnd["resolution"][1])
    scene.render.resolution_percentage = int(rnd["resolution_percentage"])
    scene.render.film_transparent = bool(rnd["film_transparent"])
    scene.render.image_settings.file_format = rnd["file_format"]
    scene.render.image_settings.color_mode = rnd["color_mode"]
    scene.render.use_motion_blur = bool(rnd["motion_blur"])
    scene.view_settings.view_transform = rnd["view_transform"]
    scene.view_settings.look = rnd["look"]
    for attr, val in (rnd.get("samples_applied") or {}).items():
        obj = scene.eevee if hasattr(scene, "eevee") else None
        if obj is not None and hasattr(obj, attr):
            setattr(obj, attr, val)

    # --- world -----------------------------------------------------------
    if scene.world is None:
        scene.world = bpy.data.worlds.new("ProbeWorld")
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get("Background")
    if bg is not None:
        bg.inputs[0].default_value = tuple(rnd["world_background_rgba"])
        bg.inputs[1].default_value = float(rnd["world_strength"])

    # --- lights: rebuild the recorded SUN rig ----------------------------
    for o in [x for x in scene.objects if x.type == "LIGHT"]:
        bpy.data.objects.remove(o, do_unlink=True)
    lamps = man["lights"]["lamps"]
    for rec in lamps:
        d = bpy.data.lights.new(rec["object"], "SUN")
        d.energy = rec["energy_w"]
        d.angle = rec["angle_rad"]
        d.color = tuple(rec["color_rgb"])
        ob = bpy.data.objects.new(rec["object"], d)
        scene.collection.objects.link(ob)
        ob.location = Vector(rec["location"])
        target = Vector(rec["target"])
        ob.rotation_euler = (target - ob.location).to_track_quat("-Z", "Y").to_euler()

    # --- camera ----------------------------------------------------------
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
    target = Vector(cam_rec["target"])
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()

    out_png = abspath(opt.render_out) if opt.render_out else \
        abspath(opt.out).with_suffix(".png")
    out_png.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(out_png)
    bpy.ops.render.render(write_still=True)

    # --- diff ------------------------------------------------------------
    a, size_a = load_rgb(opt.image)          # review image
    b, size_b = load_rgb(out_png)            # our re-render
    if size_a != size_b:
        res = {"sizesDiffer": [list(size_a), list(size_b)]}
    else:
        d = np.abs(a.astype(int) - b.astype(int))
        dm = d.max(axis=2)
        res = {
            "size": list(size_a),
            "maxAbsDiff": int(dm.max()),
            "meanAbsDiff": round(float(d.mean()), 4),
            "fracPixelsGt2": round(float((dm > 2).mean()), 6),
            "fracPixelsGt8": round(float((dm > 8).mean()), 6),
            "identical": bool(dm.max() == 0),
        }

    rec = {
        "schema": "r7-04-camera-validation/v1",
        "taskId": "R7-04",
        "blend": str(Path(opt.blend).resolve()),
        "manifest": str(Path(opt.manifest).resolve()),
        "reviewImage": str(Path(opt.image).resolve()),
        "reRender": str(out_png),
        "view": opt.view,
        "camera": cam_rec,
        "diff": res,
        "verdict": None,
        "meaning": None,
    }
    if res.get("identical"):
        rec["verdict"] = "reconstruction_exact"
        rec["meaning"] = ("The rebuilt camera reproduces the review image byte for "
                          "byte, so ray-cast face/UV attribution is valid.")
    elif res.get("fracPixelsGt8") is not None and res["fracPixelsGt8"] < 0.01:
        rec["verdict"] = "reconstruction_close"
        rec["meaning"] = ("The rebuilt camera reproduces the review image to within "
                          "noise (<1%% of pixels differ by >8/255); face/UV "
                          "attribution is usable, sub-pixel differences only.")
    else:
        rec["verdict"] = "reconstruction_mismatch"
        rec["meaning"] = ("The rebuilt camera does NOT reproduce the review image. "
                          "The ray-cast face/UV attribution in o05-raycast.json must "
                          "NOT be quoted; only render-level evidence is used.")

    outp = abspath(opt.out)
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("[camera-validate] wrote %s" % outp)
    print("[camera-validate] verdict=%s diff=%s" % (rec["verdict"], json.dumps(res)))
    sys.stdout.flush()
    import os
    os._exit(0)


if __name__ == "__main__":
    main()
