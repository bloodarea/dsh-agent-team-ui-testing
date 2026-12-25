"""R7-04 fixed six-view capture harness (textured + clay passes).

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_04_capture.py -- \
      --blend <path.blend> --out <dir> --label <name> \
      [--views face_closeup,front,side,back,three_quarter,pose] \
      [--neck-band lo,hi] [--match-manifest <previous formal manifest.json>] \
      [--res 1024] [--samples 24] [--seed 0] [--purpose harness_validation_only]

Fixed contract (written verbatim into manifest.json):
  - six fixed camera views: face_closeup / front / side / back / three_quarter / pose
    * pose == static pose, i.e. the asset's own resting stance ("静姿=原姿态"),
      no new pose is authored by this harness.
  - front / side / back share ONE camera distance (derived from asset bbox).
  - face_closeup frames the top 22% height band of the asset bbox.
  - neck_closeup is an EXTRA view outside the six-view contract: it frames the
    jaw-to-clavicle band (mode "neck_band", --neck-band lo,hi as fractions of
    bbox height from the bottom), same azimuth as face_closeup so the two
    close-ups are directly comparable. It exists because the head/body join is
    a neck ring: the neck close-up, not the face close-up, is the acceptance
    image for that seam. Band endpoints are meant to be measured, not guessed -
    see r7_04_neck_probe.py.
  - fixed three-point SUN rig (Key/Fill/Rim, irradiance W/m^2 + angular diameter
    recorded in the manifest). SUN irradiance is independent of distance and
    asset bbox size, so identical numbers stay comparable across assets.
  - camera clip_end is scaled to the scene: max(100.0, radius * 20.0). A huge
    clip_end (e.g. 100000) silently kills EEVEE positional lights - see
    clip_end_for() and baseline/light-rig-diagnostic.json.
  - fixed engine (EEVEE / BLENDER_EEVEE_NEXT, probed), fixed samples, fixed
    1024x1024 resolution, fixed seed.
  - two passes per view: textured (original materials) + clay (neutral grey
    override, roughness 0.5; original material slots and UVs are restored).
  - per-image sha256 + pixel size recorded.

Writes <out>/<label>/manifest.json and <out>/<label>/<label>_<view>_<pass>.png
Never saves the .blend.
For formal rechecks use an empty destination and --match-manifest: the new
bbox is still measured, but the original world-space framing is replayed.
For a separate back-of-neck control, use the same --match-manifest and bands,
--views neck_back_closeup --purpose r7_04_supplemental_review and a fresh --out.
This mirrors the original neck camera around its world target, adding two
supplemental images without changing the formal seven-view suite.
Only if EEVEE is unavailable, --engine CYCLES_CPU --purpose r7_04_cpu_control
replays the recorded camera positions with CPU Cycles. Capture both the old
signed-off and candidate blend with the same options and separate output roots.
"""
import argparse
import hashlib
import json
import math
import os
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

VIEW_ORDER = ["face_closeup", "front", "side", "back", "three_quarter", "pose"]
NECK_VIEW = "neck_closeup"
VIEW_ORDER_ALL = VIEW_ORDER + [NECK_VIEW]
NECK_BACK_VIEW = "neck_back_closeup"
SUPPLEMENTAL_PURPOSE = "r7_04_supplemental_review"
CPU_PURPOSE = "r7_04_cpu_control"

# Azimuth convention (matches R7-01 r7_01_realistic_render.py so the two
# harnesses agree on which way the Tripo assets face):
#   camera_location = target + dist * (sin(az), -cos(az), sin(el))
#   az =  90 -> camera on +X = FRONT (the Tripo character assets face +X)
#   az =   0 -> camera on -Y = side
#   az = 270 -> camera on -X = back
# (azimuth_deg, elevation_deg, lens_mm, frame_mode)
VIEW_SPEC = {
    "face_closeup":  (90.0,  0.0,  85.0, "face_band"),
    "front":         (90.0,  0.0,  50.0, "body"),
    "side":          (0.0,   0.0,  50.0, "body"),
    "back":          (270.0, 0.0,  50.0, "body"),
    "three_quarter": (135.0, 0.0,  50.0, "body"),
    "pose":          (120.0, 10.0, 50.0, "body"),
    # Extra view, outside the six-view contract: jaw -> clavicle seam
    # inspection. Same azimuth as face_closeup so the face close-up and the neck
    # close-up are directly comparable.
    NECK_VIEW:       (90.0,  0.0,  85.0, "neck_band"),
    NECK_BACK_VIEW:  (270.0, 0.0,  85.0, "neck_band"),
}

# Face band = top 22% of the asset bbox height (spec default).  Overridable with
# --face-band lo,hi (fractions from the bottom) because on a head-only asset the
# top 22% is hair, not the face.
FACE_BAND_FRAC = 0.22
DEFAULT_FACE_BAND = (1.0 - FACE_BAND_FRAC, 1.0)
# Neck band = jaw to clavicle, as fractions of bbox height from the bottom.
# These are overwritten per asset from measured values (r7_04_neck_probe.py);
# the fallback below is only so the harness still runs if one is not supplied.
DEFAULT_NECK_BAND = (0.80, 0.90)
FRAME_MARGIN = 1.12
SENSOR_WIDTH_MM = 36.0
CLIP_START = 0.001

# Fixed three-point rig, expressed as SUN lamps.
#
# Why SUN: its irradiance (W/m^2) is independent of distance and of the asset
# bbox size, so the same rig numbers mean the same thing on a head-only asset
# and on a full body; and it is immune to the camera clip-range problem that
# affects positional lights (see clip_end_for).  AREA and POINT lamps do work
# fine here as long as the camera clip_end is sane - measured values are in
# evidence/v9/r7/r7-04/baseline/light-rig-diagnostic.json.
#
# role, direction(x,y,z) toward the lamp, irradiance W/m^2, angular diameter (rad), color
LIGHT_RIG = (
    ("Key",  (-0.62, -0.78, 0.42), 3.2, 0.15, (1.00, 0.96, 0.92)),
    ("Fill", (0.78, -0.55, 0.18), 1.1, 0.35, (0.92, 0.95, 1.00)),
    ("Rim",  (0.16, 0.86, 0.52), 1.9, 0.10, (0.95, 0.97, 1.00)),
)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def png_pixel_sha256(path):
    """sha256 over the concatenated IDAT payload (decoded image, no metadata).

    Blender writes Date / RenderTime into tEXt chunks on every render, so the
    whole-file sha256 of two renders of the same frame differs even when every
    pixel is byte-identical. This hash is the one to compare across runs.
    """
    h = hashlib.sha256()
    data = path.read_bytes()
    i = 8
    while i + 8 <= len(data):
        length = int.from_bytes(data[i:i + 4], "big")
        ctype = data[i + 4:i + 8]
        if ctype == b"IDAT":
            h.update(data[i + 8:i + 8 + length])
        i += 12 + length
    return h.hexdigest()


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def mesh_objects():
    return [o for o in bpy.context.scene.objects if o.type == "MESH" and not o.hide_render]


def world_bbox(objs):
    """Union of all mesh vertices in world space, including parent transforms."""
    lo = np.array([np.inf, np.inf, np.inf])
    hi = np.array([-np.inf, -np.inf, -np.inf])
    total = 0
    for ob in objs:
        me = ob.data
        n = len(me.vertices)
        if n == 0:
            continue
        total += n
        co = np.empty(n * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        M = np.array(ob.matrix_world, dtype=np.float64)
        w = co @ M[:3, :3].T + M[:3, 3]
        lo = np.minimum(lo, w.min(axis=0))
        hi = np.maximum(hi, w.max(axis=0))
    if not total or not np.isfinite(lo).all() or not np.isfinite(hi).all():
        raise ValueError("no finite mesh bounds")
    return lo, hi, total


def pick_engine(scene):
    ids = [i.identifier for i in
           bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
    for cand in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        if cand in ids:
            scene.render.engine = cand
            return cand
    raise RuntimeError("no EEVEE engine available: %r" % (ids,))


def set_attr(obj, name, value):
    if hasattr(obj, name):
        try:
            setattr(obj, name, value)
            return True
        except Exception:
            return False
    return False


def setup_render(scene, res, samples, seed, engine_requested="EEVEE"):
    if engine_requested == "CYCLES_CPU":
        scene.render.engine = "CYCLES"
        scene.cycles.device = "CPU"
        scene.cycles.samples = samples
        scene.cycles.use_adaptive_sampling = False
        scene.cycles.use_denoising = False
        scene.cycles.max_bounces = 12
        scene.cycles.diffuse_bounces = 4
        scene.cycles.glossy_bounces = 4
        scene.cycles.transmission_bounces = 12
        scene.cycles.transparent_max_bounces = 8
        scene.cycles.volume_bounces = 0
        scene.view_settings.exposure = 0.0
        scene.view_settings.gamma = 1.0
        engine = scene.render.engine
    else:
        engine = pick_engine(scene)
    scene.render.resolution_x = res
    scene.render.resolution_y = res
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.use_motion_blur = False
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "None"

    samples_applied = {}
    if engine_requested == "CYCLES_CPU":
        samples_applied["cycles.samples"] = scene.cycles.samples
    else:
        ee = getattr(scene, "eevee", None)
        if ee is not None:
            for attr in ("taa_render_samples", "taa_samples"):
                if set_attr(ee, attr, samples):
                    samples_applied[attr] = samples
                    break
        set_attr(scene, "eevee_taa_render_samples", samples)

    seed_applied = {}
    cy = getattr(scene, "cycles", None)
    if cy is not None and set_attr(cy, "seed", seed):
        seed_applied["cycles.seed"] = seed
    # EEVEE has no RNG seed of its own; sampling is deterministic per samples
    # count. Record the requested seed anyway so the rig stays byte-stable.

    if scene.world is None:
        scene.world = bpy.data.worlds.new("R704World")
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get("Background")
    if bg is not None:
        bg.inputs[0].default_value = (0.165, 0.170, 0.185, 1.0)
        bg.inputs[1].default_value = 1.0

    rec = {
        "engine": engine,
        "engine_requested": engine_requested,
        "resolution": [res, res],
        "resolution_percentage": 100,
        "film_transparent": False,
        "color_mode": "RGB",
        "file_format": "PNG",
        "view_transform": "AgX",
        "look": "None",
        "samples_requested": samples,
        "samples_applied": samples_applied,
        "seed_requested": seed,
        "seed_applied": seed_applied,
        "motion_blur": False,
        "world_background_rgba": [0.165, 0.170, 0.185, 1.0],
        "world_strength": 1.0,
    }
    if engine_requested == "CYCLES_CPU":
        rec.update(device=scene.cycles.device, adaptive_sampling=scene.cycles.use_adaptive_sampling,
                   denoising=scene.cycles.use_denoising,
                   bounces={k: getattr(scene.cycles, k) for k in (
                       "max_bounces", "diffuse_bounces", "glossy_bounces", "transmission_bounces",
                       "transparent_max_bounces", "volume_bounces")},
                   exposure=scene.view_settings.exposure, gamma=scene.view_settings.gamma)
    return rec


def scene_radius(lo, hi):
    """Bounding-sphere radius of the asset bbox."""
    return float(np.linalg.norm((hi - lo) / 2.0))


def clip_end_for(radius):
    """Camera clip_end scaled to the scene.

    DO NOT use a huge clip_end here. Measured on realistic-body with a black
    world and a single AREA lamp (see r7_04_light_diag.py /
    baseline/light-rig-diagnostic.json):
        clip_end=100000 -> mean 0.000327, identical to "no light"
        clip_end=1000   -> mean 0.085656, lamp works
    i.e. an oversized camera clip range makes EEVEE's positional lights
    (AREA / POINT / SPOT) contribute nothing. SUN still works either way.
    Keep the range near the asset: max(100, radius * 20).
    """
    return max(100.0, float(radius) * 20.0)


def ensure_camera(scene, clip_end):
    cam = scene.camera
    if cam is None:
        data = bpy.data.cameras.new("R704Camera")
        cam = bpy.data.objects.new("R704Camera", data)
        scene.collection.objects.link(cam)
        scene.camera = cam
    cam.data.type = "PERSP"
    cam.data.sensor_fit = "AUTO"
    cam.data.sensor_width = SENSOR_WIDTH_MM
    cam.data.clip_start = CLIP_START
    cam.data.clip_end = float(clip_end)
    return cam


def ensure_lights(scene, center, radius, gain=1.0):
    """Fixed three-point SUN rig. Sun irradiance is scale independent."""
    existing = [o for o in scene.objects if o.type == "LIGHT"]
    for o in existing:
        bpy.data.objects.remove(o, do_unlink=True)
    rig = []
    c = Vector((float(center[0]), float(center[1]), float(center[2])))
    for role, d, irradiance, angle, color in LIGHT_RIG:
        v = Vector(d).normalized()
        # Sun position is irrelevant to shading; place it on the direction ray
        # only so the rig is inspectable in the viewport.
        pos = c + v * (radius * 3.0 + 1.0)
        d_light = bpy.data.lights.new("R704." + role, "SUN")
        d_light.energy = irradiance * gain
        d_light.angle = angle
        d_light.color = color
        d_light.use_shadow = True
        ob = bpy.data.objects.new("R704." + role, d_light)
        scene.collection.objects.link(ob)
        ob.location = pos
        look_at(ob, c)
        rig.append({
            "role": role,
            "type": "SUN",
            "object": ob.name,
            "location": [round(float(x), 6) for x in pos],
            "target": [round(float(x), 6) for x in c],
            "energy_w": round(float(d_light.energy), 6),
            "irradiance_w_m2": round(float(d_light.energy), 6),
            "angle_rad": round(float(d_light.angle), 6),
            "color_rgb": [round(float(x), 4) for x in color],
            "direction_unit": [round(float(x), 6) for x in v],
            "energy_formula": "irradiance * light_gain  (SUN energy = W/m^2)",
            "irradiance_base": irradiance,
            "light_gain": gain,
            "scale_note": "SUN irradiance is independent of asset bbox size",
        })
    return rig


def camera_distance(fit_height, lens):
    half_angle = math.atan((SENSOR_WIDTH_MM * 0.5) / lens)
    return (fit_height * 0.5) / math.tan(half_angle) * FRAME_MARGIN


def plan_views(lo, hi, requested, face_band=DEFAULT_FACE_BAND, clip_end=None,
               neck_band=DEFAULT_NECK_BAND):
    ctr = (lo + hi) / 2.0
    size = hi - lo
    H = float(size[2])
    Wx = float(size[0])
    Wy = float(size[1])
    if clip_end is None:
        clip_end = clip_end_for(scene_radius(lo, hi))
    fit_body = max(H, Wx, Wy, 1e-6)
    f_lo, f_hi = float(face_band[0]), float(face_band[1])
    band_lo_z = float(lo[2]) + f_lo * H
    band_hi_z = float(lo[2]) + f_hi * H
    band_ctr_z = 0.5 * (band_lo_z + band_hi_z)
    fit_face = (f_hi - f_lo) * H
    n_lo, n_hi = float(neck_band[0]), float(neck_band[1])
    neck_lo_z = float(lo[2]) + n_lo * H
    neck_hi_z = float(lo[2]) + n_hi * H
    neck_ctr_z = 0.5 * (neck_lo_z + neck_hi_z)
    fit_neck = (n_hi - n_lo) * H
    plans = []
    for view in requested:
        az, el, lens, mode = VIEW_SPEC[view]
        if mode == "face_band":
            target = [float(ctr[0]), float(ctr[1]), band_ctr_z]
            fit = fit_face
        elif mode == "neck_band":
            target = [float(ctr[0]), float(ctr[1]), neck_ctr_z]
            fit = fit_neck
        else:
            target = [float(ctr[0]), float(ctr[1]), float(ctr[2])]
            fit = fit_body
        dist = camera_distance(fit, lens)
        a = math.radians(az)
        e = math.radians(el)
        # az=90 -> camera on +X (front); az=0 -> -Y (side); az=270 -> -X (back)
        horiz = Vector((math.sin(a), -math.cos(a), 0.0))
        dirv = Vector((horiz.x * math.cos(e), horiz.y * math.cos(e), math.sin(e)))
        loc = Vector(target) + dirv * dist
        plans.append({
            "view": view,
            "azimuth_deg": az,
            "elevation_deg": el,
            "lens_mm": lens,
            "frame_mode": mode,
            "fit_height": round(fit, 6),
            "distance": round(dist, 6),
            "location": [round(float(x), 6) for x in loc],
            "target": [round(float(x), 6) for x in target],
            "frame_margin": FRAME_MARGIN,
            "sensor_width_mm": SENSOR_WIDTH_MM,
            "sensor_fit": "AUTO",
            "clip_start": CLIP_START,
            "clip_end": round(float(clip_end), 6),
        })
    return plans, {
        "bbox_min": [round(float(x), 6) for x in lo],
        "bbox_max": [round(float(x), 6) for x in hi],
        "bbox_size": [round(float(x), 6) for x in size],
        "bbox_center": [round(float(x), 6) for x in ctr],
        "height": round(H, 6),
        "width_x": round(Wx, 6),
        "depth_y": round(Wy, 6),
        "body_fit_height": round(fit_body, 6),
        "face_band_fraction_from_bottom": [round(f_lo, 4), round(f_hi, 4)],
        "face_band_fraction_default": [round(DEFAULT_FACE_BAND[0], 4), 1.0],
        "face_band_z": [round(band_lo_z, 6), round(band_hi_z, 6)],
        "face_fit_height": round(fit_face, 6),
        "neck_band_fraction_from_bottom": [round(n_lo, 4), round(n_hi, 4)],
        "neck_band_z": [round(neck_lo_z, 6), round(neck_hi_z, 6)],
        "neck_fit_height": round(fit_neck, 6),
        "neck_band_frac_of_face_band": round(
            ((n_hi - n_lo) / (f_hi - f_lo)) if (f_hi - f_lo) > 0 else 0.0, 4),
    }


def back_neck_plan(front_neck):
    """Keep the exact neck target, lens, fit and distance; reverse its axis."""
    plan = dict(front_neck)
    plan["view"] = NECK_BACK_VIEW
    plan["azimuth_deg"] = 270.0
    plan["location"] = [round(2 * t - p, 6) for t, p in
                        zip(front_neck["target"], front_neck["location"])]
    return plan


def match_framing(path, label, plans, bbox, render, cpu_control=False):
    """Reuse the recorded world framing, never alter the measured asset bbox."""
    ref = json.loads(path.read_text(encoding="utf-8"))
    requested = [c["view"] for c in plans]
    reference_render = ref["render"]
    if cpu_control:
        # CPU results have their own pairwise baseline. Keep the reference's
        # common output settings and do not claim EEVEE equivalence.
        changed = {"engine", "engine_requested", "samples_applied"}
        render_matches = (render.get("engine") == "CYCLES" and render.get("device") == "CPU"
                          and all(render.get(k) == v for k, v in reference_render.items()
                                  if k not in changed))
    else:
        render_matches = reference_render == render
    if (ref.get("taskId") != "R7-04" or ref.get("label") != label
            or ref.get("purpose") != "r7_04_formal_review" or not render_matches
            or requested not in (VIEW_ORDER_ALL, [NECK_BACK_VIEW])
            or ref["viewsRequested"] != VIEW_ORDER_ALL
            or [c["view"] for c in ref["cameras"]] != VIEW_ORDER_ALL):
        raise ValueError("formal capture reference or requested views/render do not match")
    for key in ("face_band_fraction_from_bottom", "neck_band_fraction_from_bottom"):
        if bbox[key] != ref["bbox"][key]:
            raise ValueError("not the original measured band: " + key)
    previous_plans = ref["cameras"]
    mode = "fixed_world_framing"
    if requested == [NECK_BACK_VIEW]:
        previous_plans = [back_neck_plan(previous_plans[-1])]
        mode = "mirrored_world_neck_framing"
    for plan, previous in zip(plans, previous_plans):
        for key in ("location", "target", "distance", "fit_height", "clip_end"):
            plan[key] = previous[key]
        if plan != previous:
            raise ValueError("camera contract changed: " + plan["view"])
        if previous["clip_end"] != ref["cameraClip"]["clip_end"]:
            raise ValueError("inconsistent reference clip_end")
    return {"manifest": str(path), "sha256": sha256_file(path),
             "blendSha256": ref["blendSha256"], "mode": mode}


def apply_clay(objs):
    clay = bpy.data.materials.new("R704Clay")
    clay.use_nodes = True
    bsdf = next(n for n in clay.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (0.60, 0.595, 0.585, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.5
    bsdf.inputs["Metallic"].default_value = 0.0
    # Preserve slot count and polygon material indices. Clearing a mesh's
    # slots resets the face indices, so restoring only the materials by name
    # would not restore the original appearance. Snapshot shared meshes once
    # and save object-linked overrides before changing any shared data.
    meshes = {ob.data.as_pointer(): ob.data for ob in objs}
    mesh_slots = [(me, list(me.materials)) for me in meshes.values()]
    object_slots = [(ob, i, slot.material) for ob in objs
                    for i, slot in enumerate(ob.material_slots)
                    if slot.link == "OBJECT"]
    saved = mesh_slots, object_slots
    try:
        for me, materials in mesh_slots:
            if materials:
                for i in range(len(materials)):
                    me.materials[i] = clay
            else:
                me.materials.append(clay)
        for ob, i, _ in object_slots:
            ob.material_slots[i].material = clay
    except Exception:
        restore_materials(saved)
        raise
    return clay, saved


def restore_materials(saved):
    mesh_slots, object_slots = saved
    for me, materials in mesh_slots:
        if materials:
            for i, mat in enumerate(materials):
                me.materials[i] = mat
        elif me.materials:
            me.materials.pop(index=0)
    for ob, i, mat in object_slots:
        ob.material_slots[i].material = mat


def emulate_cpu_camera_backface_culling():
    """Cycles ignores Eevee material culling; reproduce camera visibility.

    The join CPU probe uses this same camera-ray transparency rule. Only
    materials with camera backface culling enabled are changed in memory.
    The clay material is created later and remains double-sided.
    """
    names = []
    for mat in bpy.data.materials:
        if not mat.use_nodes or not mat.use_backface_culling:
            continue
        tree = mat.node_tree
        output = next((n for n in tree.nodes
                       if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None)
        if output is None or not output.inputs["Surface"].is_linked:
            continue
        link = output.inputs["Surface"].links[0]
        original = link.from_socket
        tree.links.remove(link)
        geo = tree.nodes.new("ShaderNodeNewGeometry")
        ray = tree.nodes.new("ShaderNodeLightPath")
        product = tree.nodes.new("ShaderNodeMath")
        product.operation = "MULTIPLY"
        tree.links.new(geo.outputs["Backfacing"], product.inputs[0])
        tree.links.new(ray.outputs["Is Camera Ray"], product.inputs[1])
        transparent = tree.nodes.new("ShaderNodeBsdfTransparent")
        mix = tree.nodes.new("ShaderNodeMixShader")
        tree.links.new(product.outputs[0], mix.inputs[0])
        tree.links.new(original, mix.inputs[1])
        tree.links.new(transparent.outputs[0], mix.inputs[2])
        tree.links.new(mix.outputs[0], output.inputs["Surface"])
        names.append(mat.name)
    return sorted(names)


def render_pass(scene, cam, plans, out_dir, label, tag, rec_files, note):
    for plan in plans:
        cam.location = Vector(plan["location"])
        look_at(cam, plan["target"])
        cam.data.lens = plan["lens_mm"]
        name = "%s_%s_%s.png" % (label, plan["view"], tag)
        path = out_dir / name
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        if not path.exists():
            raise RuntimeError("render produced no file: %s" % path)
        img = bpy.data.images.load(str(path), check_existing=False)
        w, h = int(img.size[0]), int(img.size[1])
        bpy.data.images.remove(img)
        rec = {
            "view": plan["view"],
            "pass": tag,
            "file": name,
            "path": str(path),
            "pixel_size": [w, h],
            "sha256": sha256_file(path),
            "pixelSha256": png_pixel_sha256(path),
            "sha256Note": ("whole-file sha256 includes Blender's Date/RenderTime "
                           "tEXt chunks, so it changes between identical runs; "
                           "compare pixelSha256 for determinism"),
            "bytes": path.stat().st_size,
            "camera": {
                "location": plan["location"],
                "target": plan["target"],
                "lens_mm": plan["lens_mm"],
                "distance": plan["distance"],
                "azimuth_deg": plan["azimuth_deg"],
                "elevation_deg": plan["elevation_deg"],
                "frame_mode": plan["frame_mode"],
                "fit_height": plan["fit_height"],
            },
            "note": note,
        }
        rec_files.append(rec)
        print("[r7-04] wrote %s (%dx%d, %d bytes)" % (name, w, h, rec["bytes"]))


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--blend", required=True)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--label", required=True)
    ap.add_argument("--match-manifest", type=Path,
                    help="lock seven formal cameras, or mirror its neck camera for a separate control")
    ap.add_argument("--views", default=",".join(VIEW_ORDER))
    ap.add_argument("--res", type=int, default=1024)
    ap.add_argument("--samples", type=int, default=24)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--engine", choices=("EEVEE", "CYCLES_CPU"), default="EEVEE")
    ap.add_argument("--purpose", default="harness_validation_only")
    ap.add_argument("--light-gain", type=float, default=1.6,
                    help="multiplier on the three-point rig energies; the rig is "
                         "SUN-based so this stays asset-size independent")
    ap.add_argument("--face-band", default=None,
                    help="lo,hi fractions of bbox height from the bottom used by "
                         "face_closeup; default is the spec's top 22%% (0.78,1.0)")
    ap.add_argument("--neck-band", default=None,
                    help="lo,hi fractions of bbox height from the bottom used by "
                         "neck_closeup (jaw-to-clavicle band). Measure it with "
                         "r7_04_neck_probe.py; default fallback is 0.80,0.90")
    opt = ap.parse_args(argv)

    face_band = DEFAULT_FACE_BAND
    face_band_source = "spec_default_top22pct"
    if opt.face_band:
        parts = [p.strip() for p in opt.face_band.split(",") if p.strip()]
        if len(parts) != 2:
            raise SystemExit("--face-band expects lo,hi (got %r)" % opt.face_band)
        face_band = (float(parts[0]), float(parts[1]))
        if not (0.0 <= face_band[0] < face_band[1] <= 1.0):
            raise SystemExit("--face-band out of range: %r" % (face_band,))
        face_band_source = "cli_override"

    neck_band = DEFAULT_NECK_BAND
    neck_band_source = "fallback_default"
    if opt.neck_band:
        parts = [p.strip() for p in opt.neck_band.split(",") if p.strip()]
        if len(parts) != 2:
            raise SystemExit("--neck-band expects lo,hi (got %r)" % opt.neck_band)
        neck_band = (float(parts[0]), float(parts[1]))
        if not (0.0 <= neck_band[0] < neck_band[1] <= 1.0):
            raise SystemExit("--neck-band out of range: %r" % (neck_band,))
        neck_band_source = "cli_override_measured"

    blend = Path(opt.blend).resolve()
    if not blend.exists():
        raise SystemExit("blend not found: %s" % blend)
    out_root = Path(opt.out).resolve()
    out_dir = out_root / opt.label
    requested = [v.strip() for v in opt.views.split(",") if v.strip()]
    bad = [v for v in requested if v not in VIEW_SPEC]
    if bad:
        ap.error("unknown views: %r ; allowed: %r" % (bad, list(VIEW_SPEC)))
    cpu_control = opt.purpose == CPU_PURPOSE
    if cpu_control != (opt.engine == "CYCLES_CPU") or (cpu_control and not opt.match_manifest):
        ap.error("CYCLES_CPU requires the separate CPU control purpose and --match-manifest")
    supplemental = (opt.purpose == SUPPLEMENTAL_PURPOSE
                    or (cpu_control and requested == [NECK_BACK_VIEW]))
    if supplemental or NECK_BACK_VIEW in requested:
        if not (supplemental and requested == [NECK_BACK_VIEW] and opt.match_manifest):
            ap.error("neck_back_closeup requires its own supplemental purpose and --match-manifest")
    if opt.match_manifest:
        if (not (supplemental or ((opt.purpose == "r7_04_formal_review" or cpu_control)
                                 and requested == VIEW_ORDER_ALL)) or not opt.neck_band
                or opt.label not in ("anime", "realistic") or not opt.match_manifest.is_file()):
            ap.error("--match-manifest requires seven formal views or the supplemental neck view, "
                     "a formal input manifest, line and --neck-band")
        if out_dir.exists() and any(out_dir.iterdir()):
            ap.error("use an empty capture directory: %s" % out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if NECK_VIEW in requested and not opt.neck_band:
        print("[r7-04] WARNING: neck_closeup requested without --neck-band; "
              "using fallback band %r" % (DEFAULT_NECK_BAND,))

    blend_sha = sha256_file(blend)
    bpy.ops.wm.open_mainfile(filepath=str(blend), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    # A split asset has children with local origins. Flush parent transforms
    # before reading matrix_world for the union bbox.
    bpy.context.view_layer.update()

    objs = mesh_objects()
    if not objs:
        raise SystemExit("no renderable MESH object in %s" % blend)
    lo, hi, total_verts = world_bbox(objs)
    radius = scene_radius(lo, hi)
    clip_end = clip_end_for(radius)

    render_cfg = setup_render(scene, opt.res, opt.samples, opt.seed, opt.engine)
    if opt.match_manifest:
        # An imported camera may have a parent, constraints or a lens shift.
        scene.camera = None
        scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1.0
        scene.render.use_border = False
        bpy.context.view_layer.material_override = None
    plans, bbox_rec = plan_views(lo, hi, requested, face_band, clip_end=clip_end,
                                  neck_band=neck_band)
    reference_meta = None
    if opt.match_manifest:
        reference_meta = match_framing(opt.match_manifest.resolve(), opt.label,
                                       plans, bbox_rec, render_cfg, cpu_control=cpu_control)
        clip_end = plans[0]["clip_end"]
    cam = ensure_camera(scene, clip_end)
    center = ((lo + hi) / 2.0).tolist()
    lights = ensure_lights(scene, center, radius, opt.light_gain)
    bbox_rec["face_band_source"] = face_band_source
    bbox_rec["neck_band_source"] = neck_band_source
    bbox_rec["neck_band_why"] = (
        "Neck band endpoints are measured from a horizontal cross-section "
        "profile (r7_04_neck_probe.py -> probe/neck-profile-*.json): the "
        "clavicle end sits at the top of the collar/shoulder shell, the jaw "
        "end at the bottom of the head shell. The band deliberately includes "
        "some shoulder and some jaw so the join ring is fully inside frame.")

    rec = {
        "schema": "r7-04-capture/v1",
        "taskId": "R7-04",
        "purpose": opt.purpose,
        "purposeNote": {
            "harness_validation_only": "工装验证基线，不得作为装配后正式验收图",
            "r7_04_formal_review": ("装配定稿件的正式复核图；审阅依据见同级 "
                                    "review.md"),
            SUPPLEMENTAL_PURPOSE: "同原颈部取景的颈后补充图，独立于正式七机位套图。",
            CPU_PURPOSE: "CPU Cycles 复跑控制图，仅与同设置的 CPU 对照件配对。",
        }.get(opt.purpose),
        "label": opt.label,
        "blend": str(blend),
        "blendSha256": blend_sha,
        "blendBytes": blend.stat().st_size,
        "blenderVersion": bpy.app.version_string,
        "meshObjects": [o.name for o in objs],
        "vertexCount": int(total_verts),
        "bbox": bbox_rec,
        "render": render_cfg,
        "cameraClip": {
            "clip_start": CLIP_START,
            "clip_end": round(float(clip_end), 6),
            "radius": round(float(radius), 6),
            "formula": ("fixed reference clip_end" if reference_meta else
                        "clip_end = max(100.0, radius * 20.0)"),
            "why": ("An oversized camera clip_end (e.g. 100000) makes EEVEE's "
                    "positional lights (AREA/POINT/SPOT) contribute nothing; "
                    "measured on this rig, see baseline/light-rig-diagnostic.json. "
                    "clip_end is kept near the asset scale."),
        },
        "lights": {"rig": "three_point_sun", "count": len(lights),
                   "lightGain": opt.light_gain, "lamps": lights,
                   "whySun": ("SUN irradiance (W/m^2) is independent of distance "
                              "and asset bbox size, so identical rig numbers stay "
                              "comparable across assets; SUN also works at any "
                              "camera clip range, unlike positional lights. "
                              "AREA/POINT do work at a sane clip_end - see "
                              "baseline/light-rig-diagnostic.json.")},
        "viewsRequested": requested,
        "viewsAvailable": VIEW_ORDER_ALL + ([NECK_BACK_VIEW] if supplemental else []),
        "viewsContract": VIEW_ORDER,
        "extraViews": [NECK_VIEW] + ([NECK_BACK_VIEW] if supplemental else []),
        "extraViewNote": ("neck_closeup 是六类图之外的附加机位：取景下颌→锁骨，"
                          "是头身接合处（颈环）的验收图；clay 版为关键证据。"),
        "viewDefinitions": {k: {"azimuth_deg": v[0], "elevation_deg": v[1],
                                "lens_mm": v[2], "frame_mode": v[3]}
                            for k, v in VIEW_SPEC.items()
                            if supplemental or k != NECK_BACK_VIEW},
        "poseNote": "pose 机位 = 静姿（静姿=原姿态，未新增动作）",
        "neckCloseupNote": (
            "neck_closeup: az=90 (same front axis as face_closeup), "
            "frame_mode=neck_band, band=%r of bbox height from the bottom. "
            "Front axis only: a back-of-neck seam is NOT covered by this view."
            % (list(neck_band),)),
        "orientation": {
            "frontAxis": "+X",
            "azimuthFormula": "cam_loc = target + dist*(sin(az), -cos(az), sin(el))",
            "azimuthByView": {v: VIEW_SPEC[v][0] for v in requested},
            "conventionSource": "matches r7_01_realistic_render.py (front az=90)",
        },
        "cameras": plans,
        "files": [],
    }

    if reference_meta:
        rec["cameraReference"] = reference_meta
    if supplemental:
        rec["neckBackCloseupNote"] = ("az=270: the original neck_closeup target, "
                                      "fit and lens replayed from the opposite axis.")
    tex_note = "textured pass: original materials untouched"
    if cpu_control:
        rec["cpuCameraBackfaceCulling"] = {
            "rule": "camera rays and backfacing -> transparent for culling-enabled materials",
            "materials": emulate_cpu_camera_backface_culling(),
        }
        tex_note = "textured pass: CPU camera-backface emulation of original culling setting"
    render_pass(scene, cam, plans, out_dir, opt.label, "tex", rec["files"], tex_note)

    clay, saved = apply_clay(objs)
    rec["clay"] = {
        "material": clay.name,
        "baseColorLinear": [0.60, 0.595, 0.585, 1.0],
        "roughness": 0.5,
        "metallic": 0.0,
        "note": "覆盖材质为中性灰 clay，保留原 UV；渲染后恢复原材质槽",
    }
    try:
        render_pass(scene, cam, plans, out_dir, opt.label, "clay", rec["files"],
                    "clay pass: neutral grey override (roughness 0.5)")
    finally:
        restore_materials(saved)
        rec["clay"]["restored"] = True

    rec["fileCount"] = len(rec["files"])
    manifest = out_dir / "manifest.json"
    manifest.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8")
    print("[r7-04] manifest: %s (%d images)" % (manifest, len(rec["files"])))
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
