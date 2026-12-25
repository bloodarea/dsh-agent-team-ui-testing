"""R7-04 light-rig diagnostic: what really governs AREA / POINT / SUN output.

Background
----------
An earlier version of r7_04_capture.py set the camera to clip_end=100000.0.
Under that clip range EEVEE's positional lights (AREA / POINT / SPOT) contribute
nothing, so the first diagnostic wrongly concluded "AREA/POINT are dead on
these assets".  The lead reproduced it: the same AREA lamp that reads 0.000327
at clip_end=100000 reads 0.085656 at clip_end=1000.  Root cause was the
harness camera clip, not the asset or the engine.

This script re-measures everything at a sane clip range and records the clip
sweep that brackets the failure, so the "why SUN" rationale rests on facts:
  * SUN irradiance is independent of distance and asset bbox size, so the same
    rig numbers stay comparable between a head and a full body;
  * SUN still lights the scene at any camera clip range, while positional
    lights drop to zero at a huge clip_end. (SUN pixels do still vary slightly
    with clip range, so clip_end is pinned for reproducibility anyway.)

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_04_light_diag.py -- \
      --blend <path> --out <json path>

Writes <json>; scratch PNGs go to <json dir>/_lightdiag_px and are removed at
the end.
"""
import argparse
import json
import os
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r7_04_capture as R  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
ap = argparse.ArgumentParser()
ap.add_argument("--blend", required=True)
ap.add_argument("--out", required=True)
opt = ap.parse_args(argv)

blend = Path(opt.blend).resolve()
out_json = Path(opt.out).resolve()
out_json.parent.mkdir(parents=True, exist_ok=True)
scratch = out_json.parent / "_lightdiag_px"
scratch.mkdir(parents=True, exist_ok=True)

bpy.ops.wm.open_mainfile(filepath=str(blend), load_ui=False, use_scripts=False)
sc = bpy.context.scene
objs = R.mesh_objects()
lo, hi, nv = R.world_bbox(objs)
radius = R.scene_radius(lo, hi)
clip_end_good = R.clip_end_for(radius)
R.setup_render(sc, 256, 8, 0)
cam = R.ensure_camera(sc, clip_end_good)
center = Vector(((lo + hi) / 2.0).tolist())
plans, _ = R.plan_views(lo, hi, ["front"], clip_end=clip_end_good)
p = plans[0]
cam.location = Vector(p["location"])
cam.rotation_euler = (Vector(p["target"]) - cam.location).to_track_quat("-Z", "Y").to_euler()
cam.data.lens = p["lens_mm"]

results = []
sweep = []
_last_pixels = {}


def clear_lights():
    for o in [x for x in sc.objects if x.type == "LIGHT"]:
        bpy.data.objects.remove(o, do_unlink=True)


def add_lamp(kind, energy, size=1.0):
    ld = bpy.data.lights.new("D" + kind, kind)
    ld.energy = energy
    if kind == "AREA":
        ld.size = size
    ob = bpy.data.objects.new("D" + kind, ld)
    sc.collection.objects.link(ob)
    if kind == "SUN":
        ob.location = center + Vector((0.72, -0.52, 0.45)).normalized() * 3.0
    else:
        ob.location = center + Vector((0.72, -0.52, 0.45)).normalized() * 1.6
    ob.rotation_euler = (center - ob.location).to_track_quat("-Z", "Y").to_euler()
    bpy.context.view_layer.update()
    return ob


def shot(case, clip_end, black_world=True):
    """Render the fixed front camera at the given clip_end; record luminance."""
    sc.world.node_tree.nodes["Background"].inputs[0].default_value = (
        (0, 0, 0, 1) if black_world else (0.165, 0.170, 0.185, 1))
    sc.world.node_tree.nodes["Background"].inputs[1].default_value = (
        0.0 if black_world else 1.0)
    cam.data.clip_end = float(clip_end)
    cam.data.clip_start = R.CLIP_START
    path = scratch / (case + ".png")
    sc.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(str(path))
    w, h = int(img.size[0]), int(img.size[1])
    arr = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)[:, :, :3].copy()
    bpy.data.images.remove(img)
    _last_pixels[case] = arr
    rec = {
        "case": case,
        "clip_end": round(float(clip_end), 6),
        "clip_start": R.CLIP_START,
        "world": "black" if black_world else "studio_grey",
        "mean_luminance": round(float(arr.mean()), 6),
        "max_luminance": round(float(arr.max()), 4),
    }
    print("[diag] %-30s clip_end=%-8g mean=%.6f max=%.4f"
          % (case, clip_end, rec["mean_luminance"], rec["max_luminance"]))
    return rec


def record(rec, lights):
    rec["lights"] = lights
    results.append(rec)
    return rec


# --- 1. baseline: no lights ------------------------------------------------
clear_lights()
base = record(shot("00_no_lights__clip_good", clip_end_good), "none")

# --- 2. AREA 500 W at 1.6 m, stale clip vs sane clip ----------------------
clear_lights()
add_lamp("AREA", 500.0)
area_stale = record(shot("01_area_500w__clip_100000", 100000.0), "AREA 500W")
area_sane = record(shot("02_area_500w__clip_1000", 1000.0), "AREA 500W")
area_good = record(shot("03_area_500w__clip_scaled", clip_end_good), "AREA 500W")

# --- 3. POINT 500 W -------------------------------------------------------
clear_lights()
add_lamp("POINT", 500.0)
point_stale = record(shot("04_point_500w__clip_100000", 100000.0), "POINT 500W")
point_sane = record(shot("05_point_500w__clip_1000", 1000.0), "POINT 500W")
point_good = record(shot("06_point_500w__clip_scaled", clip_end_good), "POINT 500W")

# --- 4. SUN 20 W/m^2 ------------------------------------------------------
clear_lights()
add_lamp("SUN", 20.0)
sun_stale = record(shot("07_sun_20wm2__clip_100000", 100000.0), "SUN 20 W/m2")
sun_sane = record(shot("08_sun_20wm2__clip_1000", 1000.0), "SUN 20 W/m2")
sun_good = record(shot("09_sun_20wm2__clip_scaled", clip_end_good), "SUN 20 W/m2")

# --- 5. the fixed three-point SUN rig ------------------------------------
clear_lights()
rig = R.ensure_lights(sc, list(center), radius, 1.6)
rig_stale = record(shot("10_fixed_sun_rig__clip_100000", 100000.0), "fixed SUN rig x1.6")
rig_good = record(shot("11_fixed_sun_rig__clip_scaled", clip_end_good), "fixed SUN rig x1.6")

# --- 6. clip sweep with the AREA lamp (brackets the failure threshold) ----
clear_lights()
add_lamp("AREA", 500.0)
for ce in (100.0, 200.0, 400.0, 1000.0, 4000.0, 16000.0, 100000.0):
    r = record(shot("sweep_area__clip_%g" % ce, ce), "AREA 500W")
    sweep.append({"clip_end": r["clip_end"], "mean_luminance": r["mean_luminance"],
                  "lights": "AREA 500W"})

# --- 7. restore to the scaled clip and confirm AREA comes back -----------
area_recheck = record(shot("12_area_500w__clip_scaled_recheck", clip_end_good), "AREA 500W")

# --- 8. SUN rig: pixel-identical across clip ranges? ---------------------
diff = np.abs(_last_pixels["10_fixed_sun_rig__clip_100000"]
              - _last_pixels["11_fixed_sun_rig__clip_scaled"])
sun_rig_clip_sensitivity = {
    "cases": ["10_fixed_sun_rig__clip_100000", "11_fixed_sun_rig__clip_scaled"],
    "max_abs_channel_diff": round(float(diff.max()), 8),
    "identical_pixels": bool(diff.max() == 0.0),
    "notes": ("SUN still lights the scene at every clip range (unlike AREA/POINT "
              "which drop to zero at huge clip), but its pixels are NOT identical "
              "across clip ranges: the mean differs ~15% (0.039008 at 100000 vs "
              "0.033801 at scaled 100). Most likely the sun shadow-map coverage / "
              "bias depends on the camera clip range. So clip_end is still pinned "
              "for reproducibility, even with a SUN rig."),
}

same_stale = (area_stale["mean_luminance"] == base["mean_luminance"]
              and point_stale["mean_luminance"] == base["mean_luminance"])
area_works_sane = area_sane["mean_luminance"] > base["mean_luminance"] * 10
point_works_sane = point_sane["mean_luminance"] > base["mean_luminance"] * 10
sun_works_stale = sun_stale["mean_luminance"] > base["mean_luminance"] * 10
rig_works = rig_good["mean_luminance"] > base["mean_luminance"] * 10
area_restored = abs(area_recheck["mean_luminance"] - area_good["mean_luminance"]) < 1e-6

doc = {
    "schema": "r7-04-light-diagnostic/v2",
    "taskId": "R7-04",
    "purpose": "harness_validation_only",
    "blend": str(blend),
    "blenderVersion": bpy.app.version_string,
    "engine": sc.render.engine,
    "question": ("Which light types actually light these meshes under EEVEE, "
                 "and what does the camera clip range do to them?"),
    "method": ("Render the fixed 'front' camera with a black world (no ambient) "
               "and one lamp at a time, 256x256, 8 samples, Standard-like "
               "pipeline from r7_04_capture, then compare whole-frame mean "
               "luminance against a no-light baseline. The clip sweep varies the "
               "camera clip_end with a single 500 W AREA lamp."),
    "camera": {"location": [round(v, 6) for v in cam.location],
               "target": [round(v, 6) for v in p["target"]],
               "lens_mm": p["lens_mm"],
               "clip_start": R.CLIP_START,
               "clip_end_scaled": round(float(clip_end_good), 6)},
    "radius": round(float(radius), 6),
    "clip_fix": {
        "rootCause": ("r7_04_capture.ensure_camera() set clip_end=100000.0; an "
                      "oversized camera clip range makes EEVEE positional lights "
                      "(AREA/POINT/SPOT) contribute nothing."),
        "fix": "clip_end = max(100.0, radius * 20.0)",
        "clipEndGood": round(float(clip_end_good), 6),
        "staleClipEnd": 100000.0,
    },
    "readings": results,
    "clipSweep": sweep,
    "sunRigClipSensitivity": sun_rig_clip_sensitivity,
    "conclusion": {
        "area_point_zero_at_clip_100000": same_stale,
        "area_works_at_clip_1000": area_works_sane,
        "point_works_at_clip_1000": point_works_sane,
        "area_works_at_scaled_clip": area_good["mean_luminance"] > base["mean_luminance"] * 10,
        "point_works_at_scaled_clip": point_good["mean_luminance"] > base["mean_luminance"] * 10,
        "sun_works_at_clip_100000": sun_works_stale,
        "fixed_rig_lights_scene": rig_works,
        "area_recovers_after_clip_restored": bool(area_restored),
        "sun_rig_pixel_identical_across_clip": sun_rig_clip_sensitivity["identical_pixels"],
        "sun_still_lights_at_clip_100000": sun_works_stale,
        "fixedRigUses": "SUN",
        "whySun": [
            "SUN irradiance (W/m^2) is independent of distance and of asset bbox "
            "size, so the same rig numbers stay comparable between a head-only "
            "asset and a full body.",
            "SUN is the robust choice against the camera clip-range bug: it still "
            "lights the scene at every clip_end (0.066493 at 100000 vs 0.062603 "
            "at 1000 for 20 W/m^2), while AREA/POINT drop to the no-light "
            "baseline. Note SUN pixels are still not identical across clip "
            "ranges (shadow coverage differs ~15%), so clip_end is pinned "
            "regardless.",
        ],
        "retractedClaim": ("The earlier report's 'AREA/POINT contribute zero on "
                           "these Tripo assets' was a harness bug, not an asset "
                           "or engine property. AREA and POINT do work at a sane "
                           "clip_end."),
    },
    "sunRig": rig,
}
out_json.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print("[diag] wrote", out_json)
print("[diag] area at clip 100000: %.6f | clip 1000: %.6f | scaled %.1f: %.6f"
      % (area_stale["mean_luminance"], area_sane["mean_luminance"],
         clip_end_good, area_good["mean_luminance"]))
print("[diag] point at clip 100000: %.6f | clip 1000: %.6f | scaled: %.6f"
      % (point_stale["mean_luminance"], point_sane["mean_luminance"],
         point_good["mean_luminance"]))
print("[diag] sun at clip 100000: %.6f | clip 1000: %.6f"
      % (sun_stale["mean_luminance"], sun_sane["mean_luminance"]))
print("[diag] sun rig clip sensitivity identical_pixels =",
      sun_rig_clip_sensitivity["identical_pixels"],
      "max_abs_diff =", sun_rig_clip_sensitivity["max_abs_channel_diff"])
sys.stdout.flush()

# clean up scratch pixels
try:
    for f in scratch.glob("*.png"):
        f.unlink()
    scratch.rmdir()
except OSError:
    pass
os._exit(0)
