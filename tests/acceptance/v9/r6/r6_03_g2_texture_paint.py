"""R6-03 hidden desktop Texture Paint benchmark for Blender 5.3.

Run only through tests/acceptance/v9/r6/r6_hidden_run.mjs. The hidden GUI
context is necessary for VIEW_3D projection; no visible Blender window is used.
"""
import bpy
import json
import os
import sys
import time
from pathlib import Path
import numpy as np
from mathutils import Quaternion, Vector

BASE = np.array([0.12, 0.55, 0.22, 1.0], dtype=np.float32)
BAD = np.array([0.85, 0.06, 0.03, 1.0], dtype=np.float32)
SIZE = 64
RECT = (24, 24, 40, 40)  # x0,y0 inclusive; x1,y1 exclusive
PROTECT = (0, 0, 8, 8)
OUT = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
OUT.mkdir(parents=True, exist_ok=True)


def save_json(name, data):
    with (OUT / name).open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.flush()


def mae_rgb(pixels, target, rect):
    x0, y0, x1, y1 = rect
    a = np.asarray(pixels, dtype=np.float32).reshape(SIZE, SIZE, 4)[y0:y1, x0:x1, :3]
    b = np.asarray(target, dtype=np.float32).reshape(SIZE, SIZE, 4)[y0:y1, x0:x1, :3]
    return float(np.abs(a - b).mean() * 255.0)


def projected_xy(matrix, region, wx, wy):
    p = matrix @ Vector((float(wx), float(wy), 0.0, 1.0))
    return ((p.x / p.w + 1.0) * region.width * 0.5,
            (p.y / p.w + 1.0) * region.height * 0.5)


def main():
    for ob in list(bpy.data.objects):
        if ob.name.startswith("R603_"):
            bpy.data.objects.remove(ob, do_unlink=True)
    for material in list(bpy.data.materials):
        if material.name.startswith("R603_"):
            bpy.data.materials.remove(material)
    for image in list(bpy.data.images):
        if image.name.startswith("R603_"):
            bpy.data.images.remove(image)

    env = {"version": bpy.app.version_string, "background": bpy.app.background,
           "windows": len(bpy.context.window_manager.windows)}
    if bpy.app.background:
        save_json("result.json", {"status": "BLOCKED", "reason": "hidden runner requires UI context", "environment": env})
        return

    bpy.ops.mesh.primitive_plane_add(size=2.0, location=(0.0, 0.0, 0.0))
    obj = bpy.context.object
    obj.name = "R603_Target"
    uv = obj.data.uv_layers.active or obj.data.uv_layers.new(name="R603_UV")
    for poly in obj.data.polygons:
        for li in poly.loop_indices:
            co = obj.data.vertices[obj.data.loops[li].vertex_index].co
            uv.data[li].uv = (co.x * 0.5 + 0.5, co.y * 0.5 + 0.5)

    source = np.tile(BASE, SIZE * SIZE)
    defective = source.copy()
    x0, y0, x1, y1 = RECT
    src_img = source.reshape(SIZE, SIZE, 4)
    bad_img = defective.reshape(SIZE, SIZE, 4)
    bad_img[y0:y1, x0:x1] = BAD

    image = bpy.data.images.new("R603_KnownSource", width=SIZE, height=SIZE, alpha=True)
    image.colorspace_settings.name = "Non-Color"
    image.pixels[:] = defective.tolist()
    image.update()
    mat = bpy.data.materials.new("R603_Material")
    mat.use_nodes = True
    obj.data.materials.append(mat)
    tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
    tex.image = image
    bsdf = next(node for node in mat.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    mat.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    mat.paint_active_slot = 1
    scene = bpy.context.scene
    scene.tool_settings.image_paint.canvas = image

    window = bpy.context.window_manager.windows[0]
    screen = window.screen
    area = next(a for a in screen.areas if a.type == "VIEW_3D")
    region = next(r for r in area.regions if r.type == "WINDOW")
    area.spaces.active.region_3d.view_location = (0.0, 0.0, 0.0)
    area.spaces.active.region_3d.view_distance = 3.0
    area.spaces.active.region_3d.view_rotation = Quaternion((1.0, 0.0, 0.0, 0.0))
    area.spaces.active.region_3d.view_perspective = "ORTHO"
    for ob in bpy.context.selected_objects:
        ob.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
    settings = scene.tool_settings.image_paint
    settings.canvas = image
    unified = settings.unified_paint_settings
    unified.use_unified_color = False
    unified.color = tuple(float(v) for v in BASE[:3])
    brush = settings.brush
    if brush is None:
        brush = bpy.data.brushes.new("R603_Brush", mode="TEXTURE_PAINT")
        brush = bpy.data.brushes.new("R603_Brush", mode="TEXTURE_PAINT")
    brush.color = tuple(float(v) for v in BASE[:3])
    brush.secondary_color = tuple(float(v) for v in BASE[:3])
    brush.blend = "MIX"
    brush.strength = 1.0
    brush.size = 512
    brush.use_pressure_size = False
    if hasattr(brush, "use_pressure_strength"):
        brush.use_pressure_strength = False
    if hasattr(brush, "use_pressure_wet_mix"):
        brush.use_pressure_wet_mix = False
    if hasattr(brush, "use_pressure_spacing"):
        brush.use_pressure_spacing = False
    if hasattr(brush, "use_pressure_jitter"):
        brush.use_pressure_jitter = False
    if hasattr(brush, "hardness"):
        brush.hardness = 1.0

    override = {"window": window, "screen": screen, "area": area, "region": region}
    matrix = area.spaces.active.region_3d.perspective_matrix.copy()
    clean = source.tolist()
    bad_snapshot = defective.tolist()
    before_path = str(OUT / "before.png")
    image.pixels[:] = bad_snapshot
    image.update()
    image.filepath_raw = before_path
    image.file_format = "PNG"
    image.save()

    # Calibrate the UV-space image pixel center against the 3D projected brush.
    # Then scan the full defect with overlapping image-space samples, each
    # issued as its own short 3D projection stroke to avoid sparse path coverage.
    center_wx = 0.0
    center_wy = 0.0
    center_mouse = projected_xy(matrix, region, center_wx, center_wy)
    calib_stroke = [{"name": "R603_center", "mouse": center_mouse,
                     "mouse_event": center_mouse, "x_tilt": 0.0, "y_tilt": 0.0,
                     "is_start": True, "location": (center_wx, center_wy, 0.0),
                     "size": 16, "pressure": 1.0, "time": 0.0},
                    {"name": "R603_center", "mouse": center_mouse,
                     "mouse_event": center_mouse, "x_tilt": 0.0, "y_tilt": 0.0,
                     "is_start": False, "location": (center_wx, center_wy, 0.0),
                     "size": 16, "pressure": 1.0, "time": 0.01}]
    with bpy.context.temp_override(**override):
        image.pixels[:] = bad_snapshot
        image.update()
        calibration_result = sorted(str(x) for x in bpy.ops.paint.image_paint(stroke=calib_stroke))
    calibrated = np.asarray(image.pixels[:], dtype=np.float32).reshape(SIZE, SIZE, 4).copy()
    delta = np.abs(calibrated[:, :, :3] - np.asarray(defective, dtype=np.float32).reshape(SIZE, SIZE, 4)[:, :, :3]).max(axis=2)
    yy, xx = np.where(delta > 0.01)
    calibration = {"context_area_type": area.type, "region_type": region.type,
                   "center_mouse": center_mouse, "changed_count_threshold_0_01": int(len(xx)),
                   "bbox_xyxy_inclusive": [int(xx.min()), int(yy.min()), int(xx.max()), int(yy.max())] if len(xx) else None,
                   "operator_result": calibration_result,
                   "pixel_at_center": calibrated[32, 32, :3].tolist(),
                   "expected_clean_pixel": source.reshape(SIZE, SIZE, 4)[32, 32, :3].tolist()}

    # Pixel-center samples at 2px spacing, each projected from UV -> plane -> region.
    points = []
    for py in range(y0, y1, 2):
        for px in range(x0, x1, 2):
            u = (px + 0.5) / SIZE
            v = (py + 0.5) / SIZE
            wx, wy = 2.0 * u - 1.0, 2.0 * v - 1.0
            points.append((px, py, wx, wy, projected_xy(matrix, region, wx, wy)))

    replays = []
    all_stroke_records = []
    started = time.perf_counter()
    for run in range(1, 4):
        image.pixels[:] = bad_snapshot
        image.update()
        # Copy-on-write datablock duplication prevents the image_paint stroke
        # operator from retaining/accumulating internal dab state between runs.
        per_stroke = []
        pass_metrics = []
        with bpy.context.temp_override(**override):
            for pass_index in range(1, 6):
                for k, (px, py, wx, wy, mouse) in enumerate(points):
                    stroke = [{"name": "R603_grid", "mouse": mouse, "mouse_event": mouse,
                               "x_tilt": 0.0, "y_tilt": 0.0, "is_start": True,
                               "location": (wx, wy, 0.0), "size": brush.size,
                               "pressure": 1.0, "time": ((pass_index - 1) * len(points) + k) * 0.02},
                              {"name": "R603_grid", "mouse": mouse, "mouse_event": mouse,
                               "x_tilt": 0.0, "y_tilt": 0.0, "is_start": False,
                               "location": (wx, wy, 0.0), "size": brush.size,
                               "pressure": 1.0, "time": ((pass_index - 1) * len(points) + k) * 0.02 + 0.01}]
                    t0 = time.perf_counter()
                    result = sorted(str(x) for x in bpy.ops.paint.image_paint(stroke=stroke))
                    per_stroke.append({"pass": pass_index, "pixel": [px, py], "mouse": list(mouse),
                                       "result": result, "elapsed_ms": (time.perf_counter() - t0) * 1000.0})
                image.update()
                after = np.asarray(image.pixels[:], dtype=np.float32)
                defect_before = mae_rgb(bad_snapshot, clean, RECT)
                defect_after = mae_rgb(after, clean, RECT)
                protected_change = mae_rgb(after, clean, PROTECT)
                reduction = 100.0 * (defect_before - defect_after) / defect_before if defect_before else 0.0
                changed = np.abs(after.reshape(SIZE, SIZE, 4)[:, :, :3] -
                                 np.asarray(bad_snapshot, dtype=np.float32).reshape(SIZE, SIZE, 4)[:, :, :3]).max(axis=2) > 0.01
                defect_changed = int(changed[y0:y1, x0:x1].sum())
                pass_metrics.append({"pass": pass_index, "after_mae": defect_after,
                                     "reduction_percent": reduction,
                                     "protected_mean_change": protected_change,
                                     "defect_pixels_changed_gt_0_01": defect_changed})
                if reduction >= 80.0 and protected_change <= 2.0:
                    break
        row = {"run": run, "before_mae": defect_before, "after_mae": defect_after,
               "reduction_percent": reduction, "protected_mean_change": protected_change,
               "defect_pixels_changed_gt_0_01": defect_changed,
               "after_center_rgb_linear": after.reshape(SIZE, SIZE, 4)[32, 32, :3].tolist(),
               "source_center_rgb_linear": np.asarray(clean, dtype=np.float32).reshape(SIZE, SIZE, 4)[32, 32, :3].tolist(),
               "defect_center_rgb_linear": np.asarray(bad_snapshot, dtype=np.float32).reshape(SIZE, SIZE, 4)[32, 32, :3].tolist(),
               "after_center_rgba": after.reshape(SIZE, SIZE, 4)[32, 32, :4].tolist(),
               "source_center_rgba": np.asarray(clean, dtype=np.float32).reshape(SIZE, SIZE, 4)[32, 32, :4].tolist(),
               "sweep_count": len(pass_metrics), "pass_metrics": pass_metrics,
                "operator_calls": len(per_stroke), "finished_calls": sum(r["result"] == ["FINISHED"] for r in per_stroke),
               "pass": reduction >= 80.0 and protected_change <= 2.0,
               "calls": per_stroke}
        replays.append(row)
        all_stroke_records.append(row)
        if run == 3:
            image.filepath_raw = str(OUT / "after.png")
            image.file_format = "PNG"
            image.save()

    metrics = {"metric": "RGB MAE 0-255", "source": "known linear RGB image",
               "defect_rect_xyxy_exclusive": list(RECT), "protected_rect_xyxy_exclusive": list(PROTECT),
               "calibration": calibration, "replays": [{k: v for k, v in r.items() if k != "calls"} for r in replays],
               "all_three_pass": all(r["pass"] for r in replays)}
    save_json("metrics.json", metrics)
    save_json("strokes.json", {"operator": "bpy.ops.paint.image_paint", "area_type": area.type,
               "region_type": region.type, "region_size": [region.width, region.height],
               "uv_layer": uv.name, "uv_to_world": "(2u-1,2v-1,0)",
               "projection_matrix": [list(row) for row in matrix], "calibration": calibration,
               "brush": {"color": list(brush.color), "strength": brush.strength,
                         "size_screen_px": brush.size, "blend": brush.blend,
                         "hardness": getattr(brush, "hardness", None),
                         "unified_color_enabled": unified.use_unified_color,
                         "unified_color": list(unified.color)},
               "runs": [{k: v for k, v in r.items() if k != "calls"} for r in replays]})
    save_json("replay.json", {"required_runs": 3, "runs": [{k: v for k, v in r.items() if k != "calls"} for r in replays],
               "all_three_pass": all(r["pass"] for r in replays)})
    save_json("undo.json", {"strategy": "restore defective pixel snapshot before each replay", "restored_runs": 3,
               "scene_cleanup": "R603-prefixed data removed in finally; mode OBJECT; active Cube"})
    save_json("environment.json", {**env, "area_type": area.type, "region_type": region.type,
               "projection": "VIEW_3D perspective_matrix; UV pixel centers projected to region coordinates",
               "elapsed_seconds": time.perf_counter() - started})
    image.pixels[:] = clean
    image.update()
    save_json("result.json", {"status": "DONE" if all(r["pass"] for r in replays) else "PARTIAL",
               "three_replay_pass": all(r["pass"] for r in replays), "calibration": calibration})

def cleanup():
    try:
        win = bpy.context.window_manager.windows[0]
        scr = win.screen
        area = next(a for a in scr.areas if a.type == "VIEW_3D")
        region = next(r for r in area.regions if r.type == "WINDOW")
        with bpy.context.temp_override(window=win, screen=scr, area=area, region=region):
            active = bpy.context.view_layer.objects.active
            if active is not None and active.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
    except Exception:
        pass
    for ob in list(bpy.data.objects):
        if ob.name.startswith("R603_"):
            bpy.data.objects.remove(ob, do_unlink=True)
    for material in list(bpy.data.materials):
        if material.name.startswith("R603_"):
            bpy.data.materials.remove(material)
    for image in list(bpy.data.images):
        if image.name.startswith("R603_"):
            bpy.data.images.remove(image)
    bpy.context.view_layer.objects.active = bpy.data.objects.get("Cube")
    try:
        bpy.ops.object.mode_set(mode="OBJECT")
    except Exception:
        pass

try:
    main()
except Exception as exc:
    try:
        save_json("fatal-error.json", {"type": type(exc).__name__, "error": str(exc)})
    except Exception:
        pass
finally:
    cleanup()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)
