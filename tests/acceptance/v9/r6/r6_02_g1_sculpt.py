"""R6-02 G1 repeatable Sculpt brush repair on the hidden Blender desktop.

Run only through tests/acceptance/v9/r6/r6_hidden_run.mjs; never start a visible
Blender GUI process. Writes the evidence bundle into the caller-provided output
folder, and os._exit() is required by the hidden-window runner lifecycle.
"""
import bpy
import json
import math
import os
import statistics
import sys
import time
import tracemalloc
import traceback
import ctypes
from mathutils import Quaternion, Vector


def dump(path, value):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(value, f, indent=2, sort_keys=True)
        f.write("\n")


def percentile(values, pct):
    values = sorted(values)
    if not values:
        return None
    return values[min(len(values) - 1, max(0, math.ceil(pct * len(values)) - 1))]


def peak_process_memory():
    """Return Windows process high-water working set; null if unavailable."""
    if os.name != "nt":
        return {"peakWorkingSetBytes": None, "peakPagefileBytes": None, "error": "non-Windows host"}
    try:
        from ctypes import wintypes
        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        kernel32 = ctypes.WinDLL("Kernel32.dll", use_last_error=True)
        psapi = ctypes.WinDLL("Psapi.dll", use_last_error=True)
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.GetProcessMemoryInfo.argtypes = (ctypes.c_void_p, ctypes.POINTER(Counters), wintypes.DWORD)
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        process = kernel32.GetCurrentProcess()
        ok = psapi.GetProcessMemoryInfo(process, ctypes.byref(counters), counters.cb)
        if not ok:
            return {"peakWorkingSetBytes": None, "peakPagefileBytes": None,
                    "error": "GetProcessMemoryInfo failed", "winError": ctypes.get_last_error()}
        return {"peakWorkingSetBytes": int(counters.PeakWorkingSetSize),
                "peakPagefileBytes": int(counters.PeakPagefileUsage), "error": None}
    except Exception as exc:
        return {"peakWorkingSetBytes": None, "peakPagefileBytes": None, "error": str(exc)}


def make_stroke(area, size, points=250):
    """Centered, repeated horizontal passes; mouse coordinates use area space."""
    cx, cy = area.width * 0.5, area.height * 0.5
    # Parallel scan lines cover the fixed defect mask.  The sculpt mask below
    # pins every outside vertex, so the brush can be broad without collateral drift.
    spans = [(0, -88 + i * (176.0 / 26.0)) for i in range(27)]
    result = []
    for pass_index, (dx, dy) in enumerate(spans):
        for k in range(points):
            t = k / (points - 1)
            x = cx + dx + (t - 0.5) * 200
            y = cy + dy
            result.append({
                "name": "stroke", "mouse": (x, y), "mouse_event": (x, y),
                "location": (0.0, 0.0, 0.0), "is_start": k == 0,
                "pressure": 1.0, "time": float(pass_index * points + k),
                "size": float(size), "x_tilt": 0.0, "y_tilt": 0.0,
            })
    return result, spans


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:
        raise RuntimeError("Usage: -- <evidence-directory>")
    out = os.path.abspath(argv[0])
    os.makedirs(out, exist_ok=True)
    if bpy.app.background:
        raise RuntimeError("Hidden GUI runner expected background=False; refusing background evidence.")

    # The hidden runner uses factory-startup; remove its default cube/camera/light
    # so the G1 object is the only visible geometry in the captured renders.
    for default_name in ("Cube", "Camera", "Light"):
        default_obj = bpy.data.objects.get(default_name)
        if default_obj is not None:
            bpy.data.objects.remove(default_obj, do_unlink=True)

    # Fixture is an analytic plane, with one known Gaussian bump as the defect.
    n, extent = 61, 2.0
    step = 2.0 * extent / (n - 1)
    center, defect_radius, amplitude, sigma = (0.0, 0.0), 0.66, 0.32, 0.34
    verts, faces = [], []
    base = []
    for j in range(n):
        y = -extent + j * step
        for i in range(n):
            x = -extent + i * step
            z = amplitude * math.exp(-((x*x + y*y) / (2.0 * sigma*sigma)))
            base.append((x, y, 0.0))
            verts.append((x, y, z))
    for j in range(n - 1):
        for i in range(n - 1):
            q = j * n + i
            faces.append((q, q + 1, q + n + 1, q + n))
    mesh = bpy.data.meshes.new("G1_R602_TargetMesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    mesh.use_paint_mask = False
    obj = bpy.data.objects.new("G1_R602_SculptTarget", mesh)
    bpy.context.scene.collection.objects.link(obj)

    # Restore the prior active-object/mode/selection state when this owned target is removed.
    old_active = bpy.context.view_layer.objects.active
    old_mode = old_active.mode if old_active else "OBJECT"
    old_selected = [o.name for o in bpy.context.selected_objects]
    for o in bpy.context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj

    win = bpy.context.window_manager.windows[0]
    screen = win.screen
    area = next(a for a in screen.areas if a.type == "VIEW_3D")
    region = next(r for r in area.regions if r.type == "WINDOW")
    rv3d = area.spaces.active.region_3d
    rv3d.view_rotation = Quaternion((1.0, 0.0, 0.0, 0.0))
    rv3d.view_location = (0.0, 0.0, 0.0)
    rv3d.view_distance = 5.0
    rv3d.view_perspective = "ORTHO"

    mask = [i for i, (x, y, _) in enumerate(base)
            if (x-center[0])**2 + (y-center[1])**2 <= defect_radius**2]
    mask_set = set(mask)
    protected = [i for i in range(len(base)) if i not in set(mask)]
    # Blender's point-domain .sculpt_mask makes the geometric protection region
    # explicit and reproducible; 0=editable inside the fixed defect mask, 1=locked outside.
    sculpt_mask = mesh.attributes.new(name=".sculpt_mask", type="FLOAT", domain="POINT")
    for i, (x, y, _) in enumerate(base):
        sculpt_mask.data[i].value = 0.0 if i in mask_set else 1.0
    defect_peak = max(abs(mesh.vertices[i].co.z) for i in mask)
    rmse_before = math.sqrt(sum(mesh.vertices[i].co.z**2 for i in mask) / len(mask))
    defect_snapshot = [v.co.copy() for v in mesh.vertices]
    original_coords = [tuple(v) for v in verts]

    # Deterministic top-view render camera, independent of the UI screen capture.
    cam_data = bpy.data.cameras.new("G1_R602_Camera")
    cam = bpy.data.objects.new("G1_R602_Camera", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    cam.location = (0.0, -6.0, 4.0)
    cam.rotation_euler = (Vector((0.0, 0.0, 0.0)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = 5.6
    bpy.context.scene.camera = cam
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = 800
    scene.render.resolution_y = 800
    scene.render.resolution_percentage = 100
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "MATERIAL"
    scene.display.shading.show_cavity = True
    scene.display.shading.cavity_type = "BOTH"
    scene.display.shading.curvature_ridge_factor = 1.5
    scene.display.shading.curvature_valley_factor = 1.0
    obj.color = (0.48, 0.58, 0.72, 1.0)
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = os.path.join(out, "before.png")
    bpy.ops.render.render(write_still=True)

    # Persist an exact pre-repair Blender snapshot of the target scene.
    snapshot_path = os.path.join(out, "target_snapshot.blend")
    bpy.ops.wm.save_as_mainfile(filepath=snapshot_path, compress=True)

    # Ensure undo is initialized before the operator; force OBJECT -> SCULPT runtime setup.
    bpy.ops.ed.undo_push(message="R6-02 G1 defect baseline")
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.mode_set(mode="SCULPT")
    tool_settings = bpy.context.tool_settings.sculpt
    brush = tool_settings.brush
    if brush is None:
        brush = bpy.data.brushes.new("G1_R602_Smooth", mode="SCULPT")
        tool_settings.brush = brush
    try:
        brush.sculpt_brush_type = "SMOOTH"
    except Exception:
        pass
    brush.size = 90
    brush.strength = 1.0
    try:
        brush.use_pressure_strength = False
    except Exception:
        pass
    tool_settings.use_symmetry_x = False
    stroke, pass_spans = make_stroke(area, brush.size)

    ctx = bpy.context.copy()
    ctx["window"] = win
    ctx["screen"] = screen
    ctx["area"] = area
    ctx["region"] = region
    ctx["object"] = obj
    ctx["active_object"] = obj

    replays = []
    latency_samples = []
    tracemalloc.start()
    for replay_index in range(3):
        if replay_index:
            bpy.ops.object.mode_set(mode="OBJECT")
            for i, coord in enumerate(defect_snapshot):
                mesh.vertices[i].co = coord
            mesh.update()
            bpy.context.view_layer.update()
            bpy.ops.ed.undo_push(message="R6-02 replay defect baseline")
            bpy.ops.object.mode_set(mode="SCULPT")
        replay_start = time.perf_counter()
        with bpy.context.temp_override(**ctx):
            poll = bool(bpy.ops.sculpt.brush_stroke.poll())
            result = bpy.ops.sculpt.brush_stroke(stroke=stroke, override_location=True)
        latency_ms = (time.perf_counter() - replay_start) * 1000.0
        latency_samples.append(latency_ms)
        bpy.ops.object.mode_set(mode="OBJECT")
        bpy.context.view_layer.update()
        bpy.context.evaluated_depsgraph_get().update()
        after_rmse = math.sqrt(sum(mesh.vertices[i].co.z**2 for i in mask) / len(mask))
        reduction = (rmse_before - after_rmse) / rmse_before if rmse_before else 0.0
        protect_displacements = sorted((mesh.vertices[i].co - defect_snapshot[i]).length for i in protected)
        protect_p95 = percentile(protect_displacements, 0.95)
        changed_vertices = sum(1 for i, v in enumerate(mesh.vertices)
                               if (v.co - defect_snapshot[i]).length > 1e-7)
        max_displacement = max((v.co - defect_snapshot[i]).length for i, v in enumerate(mesh.vertices))
        passed = reduction >= 0.70 and protect_p95 <= defect_peak * 0.05
        replays.append({
            "replay": replay_index + 1, "poll": poll, "operatorResult": sorted(result),
            "rmseBefore": rmse_before, "rmseAfter": after_rmse, "rmseReduction": reduction,
            "protectedP95Displacement": protect_p95,
            "protectedLimit": defect_peak * 0.05,
            "changedVertices": changed_vertices, "maxDisplacement": max_displacement,
            "latencyMs": latency_ms, "passed": passed,
        })

    _, python_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    process_memory = peak_process_memory()
    final_after = math.sqrt(sum(mesh.vertices[i].co.z**2 for i in mask) / len(mask))
    scene.render.filepath = os.path.join(out, "after.png")
    bpy.ops.render.render(write_still=True)

    # Explicit undo probe: the baseline undo_push is immediately before repair.
    undo_record = {"attempted": True, "result": None, "matchesDefectSnapshot": False,
                   "targetStillPresent": True}
    try:
        undo_record["result"] = sorted(bpy.ops.ed.undo())
        if obj.name in bpy.data.objects:
            bpy.ops.object.mode_set(mode="OBJECT")
            undo_record["targetStillPresent"] = True
            undo_record["matchesDefectSnapshot"] = all(
                (mesh.vertices[i].co - defect_snapshot[i]).length <= 1e-7
                for i in range(len(defect_snapshot)))
        else:
            undo_record["targetStillPresent"] = False
    except Exception as exc:
        undo_record["error"] = str(exc)

    latencies = [r["latencyMs"] for r in replays]
    metrics = {
        "status": "PASS" if all(r["passed"] for r in replays) else "FAIL",
        "grid": {"vertices": len(verts), "faces": len(faces), "resolution": n,
                 "extent": extent, "step": step},
        "defect": {"shape": "Gaussian bump", "center": list(center), "radius": defect_radius,
                   "maskVertices": len(mask), "amplitude": amplitude, "sigma": sigma,
                   "initialPeak": defect_peak},
        "rmseBefore": rmse_before, "rmseAfter": final_after,
        "rmseReduction": (rmse_before-final_after)/rmse_before,
        "requiredRmseReduction": 0.70,
        "protectedLimit": defect_peak * 0.05,
        "replays": replays, "replaysPassed": sum(1 for r in replays if r["passed"]),
        "replayCount": len(replays), "allReplaysPassed": all(r["passed"] for r in replays),
        "strokeElementCount": len(stroke), "strokePasses": len(pass_spans),
        "strokeLatencyP50Ms": statistics.median(latencies),
        "strokeLatencyP95Ms": percentile(latencies, 0.95),
        "pythonTracemallocPeakBytes": python_peak,
        "processMemory": process_memory,
        "memoryMetricNote": "Windows process high-water working set/pagefile from GetProcessMemoryInfo; Python tracemalloc is reported separately.",
        "undo": undo_record,
    }
    stroke_record = {
        "operator": "bpy.ops.sculpt.brush_stroke", "contextArea": "VIEW_3D",
        "contextRegion": "WINDOW", "areaSize": [area.width, area.height],
        "regionSize": [region.width, region.height], "overrideLocation": True,
        "brush": {"name": brush.name, "sculptBrushType": brush.sculpt_brush_type,
                  "size": brush.size, "strength": brush.strength,
                  "usePressureStrength": getattr(brush, "use_pressure_strength", None)},
    "passes": [list(v) for v in pass_spans], "elementsPerPass": 250,
        "stroke": [{k: list(v) if isinstance(v, tuple) else v for k, v in elem.items()}
                   for elem in stroke],
    }
    dump(os.path.join(out, "metrics.json"), metrics)
    dump(os.path.join(out, "strokes.json"), stroke_record)
    dump(os.path.join(out, "replay.json"), {"count": 3, "replays": replays,
         "sameDefectSnapshot": True, "sameStrokeProgram": True,
         "allPassed": all(r["passed"] for r in replays)})
    dump(os.path.join(out, "undo.json"), undo_record)
    dump(os.path.join(out, "target_snapshot.json"), {
        "savedBlend": os.path.basename(snapshot_path), "grid": [n, n],
        "referenceSurface": "z=0", "defectFormula": "z=0.32*exp(-(x*x+y*y)/(2*0.34^2))",
        "maskRule": "base-coordinate Euclidean radius <= 0.66", "maskVertexCount": len(mask),
        "maskVertexIndices": mask, "protectedVertexCount": len(protected),
        "snapshotCapturedBeforeRepair": True,
    })
    env_info = {"blenderVersion": list(bpy.app.version), "background": bpy.app.background,
                "windowCount": len(bpy.context.window_manager.windows),
                "area": "VIEW_3D", "region": "WINDOW",
                "areaSize": [area.width, area.height], "regionSize": [region.width, region.height],
                "modeBeforeStroke": "SCULPT", "brushName": brush.name,
                "operatorPoll": replays[0]["poll"], "undoPushBeforeStroke": True}
    dump(os.path.join(out, "environment.json"), env_info)
    dump(os.path.join(out, "report.json"), {"taskId": "R6-02", **metrics, "environment": env_info,
         "evidenceFiles": ["metrics.json", "strokes.json", "replay.json", "undo.json",
                           "before.png", "after.png", "target_snapshot.blend", "environment.json"]})
    print("R602_RESULT " + json.dumps({"metrics": metrics, "environment": env_info}, sort_keys=True), flush=True)

    # Remove only this fixture; do not touch other agents' objects. The child process
    # is isolated and exits immediately after evidence publication.
    try:
        if obj.name in bpy.data.objects:
            if obj.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            bpy.data.objects.remove(obj, do_unlink=True)
        if cam.name in bpy.data.objects:
            bpy.data.objects.remove(cam, do_unlink=True)
        bpy.data.meshes.remove(mesh)
    except Exception:
        pass
    os._exit(0)


try:
    main()
except Exception as exc:
    try:
        out = os.path.abspath(sys.argv[sys.argv.index("--") + 1])
        dump(os.path.join(out, "run_error.json"), {"error": str(exc), "traceback": traceback.format_exc()})
    except Exception:
        pass
    print("R602_ERROR " + str(exc), flush=True)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(1)
