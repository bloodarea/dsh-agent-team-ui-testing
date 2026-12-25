"""Native Blender operator channel with auditable state and recovery helpers.

This module is intended to be imported inside Blender. Operator calls are
always recorded as C2; callers should use the returned signatures rather than
assuming that an operator's FINISHED result changed the data.
"""
from __future__ import annotations

import hashlib
import json
import statistics
import time

import bpy


def _get(obj, name, default=None):
    try:
        return getattr(obj, name)
    except Exception:
        return default


def _id(op_id):
    parts = op_id.split(".")
    if len(parts) < 2 or any(not part.isidentifier() for part in parts):
        raise ValueError("operator id must be a dotted bpy.ops identifier")
    value = bpy.ops
    for part in parts:
        value = getattr(value, part)
    return value


def _size_pair(value):
    if value is None:
        return None
    try:
        return [int(value[0]), int(value[1])]
    except Exception:
        return None


def env_info():
    ctx = bpy.context
    wm = _get(ctx, "window_manager")
    windows = list(_get(wm, "windows", ()) or ())
    win = _get(ctx, "window")
    screen = _get(win, "screen") if win else _get(ctx, "screen")
    areas = list(_get(screen, "areas", ()) or ())
    area = _get(ctx, "area")
    region = _get(ctx, "region")
    win_size = None
    if win:
        win_size = [_get(win, "width"), _get(win, "height")]
    reg_size = [_get(region, "width"), _get(region, "height")] if region else None
    active = _get(_get(ctx, "view_layer"), "objects")
    active = _get(active, "active") if active else _get(ctx, "active_object")
    scene = _get(ctx, "scene")
    return {
        "background": bool(_get(bpy.app, "background", False)),
        "windows": len(windows),
        "areas": [str(_get(a, "type", "UNKNOWN")) for a in areas],
        "regions": [str(_get(r, "type", "UNKNOWN")) for r in (_get(area, "regions", ()) or ())],
        "window_size": win_size,
        "region_size": reg_size,
        "mode": _get(ctx, "mode"),
        "active": _get(active, "name"),
        "scene": _get(scene, "name"),
    }


def view_context():
    """Return a live VIEW_3D/WINDOW override mapping, or None."""
    ctx = bpy.context
    wm = _get(ctx, "window_manager")
    windows = list(_get(wm, "windows", ()) or ())
    current = _get(ctx, "window")
    if current and current not in windows:
        windows.insert(0, current)
    for window in windows:
        screen = _get(window, "screen")
        for area in _get(screen, "areas", ()) or ():
            if _get(area, "type") != "VIEW_3D":
                continue
            region = next((r for r in (_get(area, "regions", ()) or ())
                           if _get(r, "type") == "WINDOW"), None)
            if region is not None:
                return {"window": window, "screen": screen, "area": area,
                        "region": region, "width": _get(region, "width"),
                        "height": _get(region, "height")}
    return None


def probe_operator(op_id, use_view=False):
    result = {"opId": op_id, "exists": False, "poll": None, "error": None}
    try:
        op = _id(op_id)
        result["exists"] = True
        override = view_context() if use_view else None
        if use_view and override is None:
            result["poll"] = False
            result["error"] = "VIEW_3D/WINDOW context unavailable"
        elif override:
            with bpy.context.temp_override(**{k: override[k] for k in
                                              ("window", "screen", "area", "region")}):
                result["poll"] = bool(op.poll())
        else:
            result["poll"] = bool(op.poll())
    except Exception as exc:
        if "could not be found" in str(exc).lower() or "not found" in str(exc).lower():
            result["exists"] = False
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


def _context_override(obj, use_view):
    override = {}
    if obj is not None:
        override.update(active_object=obj, object=obj,
                        selected_objects=[obj], selected_editable_objects=[obj])
    if use_view:
        view = view_context()
        if view is None:
            raise RuntimeError("VIEW_3D/WINDOW context unavailable")
        override.update({k: view[k] for k in ("window", "screen", "area", "region")})
    return override


def call_operator(op_id, kwargs=None, obj=None, use_view=False, label=None):
    kwargs = dict(kwargs or {})
    mesh_backup = None
    if obj is not None and _get(obj, "type") == "MESH":
        try:
            mesh_backup = snapshot_mesh(obj)
        except Exception:
            mesh_backup = None
    record = {"opId": op_id, "args": kwargs, "path": "C2", "label": label,
              "pre": state_signature(obj), "result": [], "error": None,
              "post": None, "changed": False, "elapsedMs": 0.0,
              "context": {"object": _get(obj, "name") if obj else None,
                          "use_view": bool(use_view),
                          "override": []}}
    started = time.perf_counter()
    try:
        op = _id(op_id)
        override = _context_override(obj, use_view)
        record["context"]["override"] = sorted(override)
        if override:
            with bpy.context.temp_override(**override):
                if not op.poll():
                    raise RuntimeError("operator poll() returned False")
                record["result"] = sorted(str(x) for x in op(**kwargs))
        else:
            if not op.poll():
                raise RuntimeError("operator poll() returned False")
            record["result"] = sorted(str(x) for x in op(**kwargs))
    except Exception as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"
        record["recovery"] = {"attempted": bool(mesh_backup), "restored": False}
        if mesh_backup:
            try:
                record["recovery"]["restored"] = bool(restore_mesh(mesh_backup))
            except Exception as recovery_exc:
                record["recovery"]["error"] = f"{type(recovery_exc).__name__}: {recovery_exc}"
    finally:
        record["post"] = state_signature(obj)
        record["changed"] = record["pre"] != record["post"]
        record["elapsedMs"] = round((time.perf_counter() - started) * 1000.0, 3)
    return record


def state_signature(obj):
    if obj is None:
        return None
    data = _get(obj, "data")
    verts = list(_get(data, "vertices", ()) or ())
    edges = list(_get(data, "edges", ()) or ())
    faces = list(_get(data, "polygons", ()) or ())
    coords = []
    for vertex in verts:
        co = _get(vertex, "co", (0, 0, 0))
        coords.extend(round(float(c), 6) for c in co[:3])
    raw = json.dumps(coords, separators=(",", ":"), allow_nan=False).encode("utf-8")
    bbox = None
    if verts:
        values = [[float(c) for c in _get(v, "co", (0, 0, 0))[:3]] for v in verts]
        bbox = [[min(p[i] for p in values) for i in range(3)],
                [max(p[i] for p in values) for i in range(3)]]
    return {"name": _get(obj, "name"), "type": _get(obj, "type"),
            "verts": len(verts), "edges": len(edges), "faces": len(faces),
            "loops": sum(int(_get(p, "loop_total", 0)) for p in faces),
            "coordsSha": hashlib.sha256(raw).hexdigest(), "bbox": bbox,
            "modifiers": [{"name": _get(m, "name"), "type": _get(m, "type")}
                          for m in (_get(obj, "modifiers", ()) or ())]}


def image_signature(image):
    if image is None:
        return None
    pixels = list(_get(image, "pixels", ()) or ())
    raw = json.dumps([round(float(v), 7) for v in pixels],
                     separators=(",", ":"), allow_nan=False).encode("utf-8")
    return {"name": _get(image, "name"), "width": int(image.size[0]),
            "height": int(image.size[1]), "pixelsSha": hashlib.sha256(raw).hexdigest(),
            "mean": (statistics.fmean(float(v) for v in pixels) if pixels else None)}


def snapshot_mesh(obj):
    if obj is None or _get(obj, "type") != "MESH":
        raise TypeError("snapshot_mesh requires a mesh object")
    return {"object": obj, "coords": [tuple(float(c) for c in v.co[:3]) for v in obj.data.vertices],
            "signature": state_signature(obj)}


def restore_mesh(snapshot):
    obj = snapshot["object"]
    coords = snapshot["coords"]
    if len(obj.data.vertices) != len(coords):
        raise ValueError("mesh topology differs; coordinate restore is unsafe")
    for vertex, co in zip(obj.data.vertices, coords):
        vertex.co = co
    obj.data.update()
    return state_signature(obj) == snapshot["signature"]


def snapshot_image(image):
    if image is None:
        raise TypeError("snapshot_image requires an image")
    return {"image": image, "size": tuple(int(v) for v in image.size),
            "pixels": list(image.pixels[:]), "signature": image_signature(image)}


def restore_image(snapshot):
    image = snapshot["image"]
    if tuple(int(v) for v in image.size) != snapshot["size"]:
        raise ValueError("image dimensions differ; pixel restore is unsafe")
    image.pixels[:] = snapshot["pixels"]
    image.update()
    return image_signature(image) == snapshot["signature"]


def undo_push(label):
    bpy.ops.ed.undo_push(message=str(label))


def undo():
    return sorted(str(x) for x in bpy.ops.ed.undo())
