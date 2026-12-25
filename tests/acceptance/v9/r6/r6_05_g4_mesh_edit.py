#!/usr/bin/env python3
"""R6-05 G4 native mesh edit: select edge rings, move, bridge loops.

Run with Blender: blender -b --factory-startup --python-exit-code 1 --python this_file.py
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
import time
from pathlib import Path

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tests" / "acceptance" / "v9" / "_internal_tools"))
try:
    import native_channel  # type: ignore
except Exception:
    native_channel = None

OUT = ROOT / "tests" / "acceptance" / "evidence" / "v9" / "r6" / "r6-05"
OUT.mkdir(parents=True, exist_ok=True)


def call(op_id: str, label: str, **kwargs):
    """Invoke a Blender operator through the native channel when available."""
    normalized = op_id.removeprefix("bpy.ops.")
    if native_channel is not None:
        # native_channel's default signature reads obj.data (stale in Edit Mode);
        # temporarily route its pre/post sampling through the live edit BMesh.
        original_signature = native_channel.state_signature
        if bpy.context.object and bpy.context.object.mode == "EDIT":
            native_channel.state_signature = edit_state_signature
        try:
            return native_channel.call_operator(normalized, kwargs=kwargs, obj=bpy.context.object, label=label)
        finally:
            native_channel.state_signature = original_signature
    module, name = normalized.split(".", 1)
    return getattr(getattr(bpy.ops, module), name)(**kwargs)


def edit_state_signature(obj):
    """Native-channel signature adapter reading the live edit BMesh."""
    import bmesh
    bm = bmesh.from_edit_mesh(obj.data)
    bm.verts.ensure_lookup_table(); bm.edges.ensure_lookup_table(); bm.faces.ensure_lookup_table()
    coords = []
    values = []
    for vertex in bm.verts:
        co = vertex.co
        coords.extend(round(float(c), 6) for c in co[:3])
        values.append([float(c) for c in co[:3]])
    raw = json.dumps(coords, separators=(",", ":"), allow_nan=False).encode("utf-8")
    bbox = [[min(p[i] for p in values) for i in range(3)], [max(p[i] for p in values) for i in range(3)]] if values else None
    return {"name": obj.name, "type": obj.type, "verts": len(bm.verts), "edges": len(bm.edges),
            "faces": len(bm.faces), "loops": sum(len(f.loops) for f in bm.faces),
            "coordsSha": hashlib.sha256(raw).hexdigest(), "bbox": bbox,
            "modifiers": [{"name": m.name, "type": m.type} for m in obj.modifiers]}


def loop_mesh(n: int = 8):
    # Two disconnected planar n-gons. Their perimeter edges are open boundaries
    # until bridge_edge_loops creates the lateral strip.
    verts = []
    for z in (-1.0, 1.0):
        for i in range(n):
            a = 2.0 * math.pi * i / n
            verts.append((1.4 * math.cos(a), 1.4 * math.sin(a), z))
    edges = []
    for base in (0, n):
        edges.extend((base + i, base + ((i + 1) % n)) for i in range(n))
    faces = [tuple(range(n - 1, -1, -1)), tuple(range(n, 2 * n))]
    me = bpy.data.meshes.new("R6_05_BridgeLoops")
    me.from_pydata(verts, edges, faces)
    me.update(calc_edges=True)
    obj = bpy.data.objects.new("R6_05_BridgeTarget", me)
    bpy.context.collection.objects.link(obj)
    return obj, n


def edge_snapshot(obj):
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    result = {
        "selected_edges": sorted(e.index for e in obj.data.edges if e.select),
        "selected_vertices": sorted(v.index for v in obj.data.vertices if v.select),
        "edge_count": len(obj.data.edges),
        "face_count": len(obj.data.polygons),
        "vertex_count": len(obj.data.vertices),
        "open_edges": sum(1 for e in bm.edges if len(e.link_faces) == 1),
        "nonmanifold_edges": sum(1 for e in bm.edges if len(e.link_faces) > 2),
    }
    bm.free()
    return result


def render(scene, path: Path):
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def setup_render(scene, obj):
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = 480
    scene.render.resolution_y = 360
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    if scene.world is None:
        scene.world = bpy.data.worlds.new("R6_05_World")
    scene.world.color = (0.025, 0.025, 0.025)
    bpy.ops.object.camera_add(location=(3.8, -4.2, 2.7))
    cam = bpy.context.object
    cam.rotation_euler = (Vector((0, 0, 0)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.data.lens = 52
    scene.camera = cam
    bpy.ops.object.light_add(type="AREA", location=(2.5, -2.0, 4.5))
    light = bpy.context.object
    light.data.energy = 900
    light.data.shape = "DISK"
    light.data.size = 4.0
    mat = bpy.data.materials.new("R6_05_Material")
    mat.diffuse_color = (0.12, 0.42, 0.85, 1.0)
    obj.data.materials.append(mat)


def main():
    started = time.perf_counter()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    obj, n = loop_mesh()
    setup_render(scene, obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)

    # Initial state: explicitly clear factory/from_pydata default selections.
    for edge in obj.data.edges:
        edge.select = False
    for vertex in obj.data.vertices:
        vertex.select = False
    for polygon in obj.data.polygons:
        polygon.select = False
    # Two independent caps, each perimeter is a precise edge loop.
    before = edge_snapshot(obj)
    render(scene, OUT / "before.png")

    # Select only the upper loop and move along the axis.
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="DESELECT")
    bpy.ops.mesh.select_mode(type="EDGE")
    bpy.ops.object.mode_set(mode="OBJECT")
    upper_edges = list(range(n, 2 * n))
    for edge in obj.data.edges:
        edge.select = edge.index in upper_edges
    for vertex in obj.data.vertices:
        vertex.select = vertex.index in range(n, 2 * n)
    bpy.ops.object.mode_set(mode="EDIT")
    delta = 0.35
    move_op = "transform.translate"
    upper_selection = edge_snapshot(obj)["selected_edges"]
    upper_selection_exact = upper_selection == upper_edges
    move_record = call("bpy.ops.transform.translate", "R6-05 axis move", value=(0.0, 0.0, delta), orient_type="GLOBAL")
    bpy.ops.object.mode_set(mode="OBJECT")
    moved_z = [obj.data.vertices[i].co.z for i in range(n, 2 * n)]
    displacement_errors = [abs((z - 1.0) - delta) for z in moved_z]
    max_displacement_error = max(displacement_errors)
    moved_vertices = sorted(i for i, v in enumerate(obj.data.vertices) if v.co.z > 1.0 + delta * 0.5)

    # Select both perimeter loops exactly, then invoke Blender's bridge operator.
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="DESELECT")
    bpy.ops.object.mode_set(mode="OBJECT")
    both_edges = list(range(2 * n))
    for edge in obj.data.edges:
        edge.select = edge.index in both_edges
    for vertex in obj.data.vertices:
        vertex.select = vertex.index in both_edges
    bpy.ops.object.mode_set(mode="EDIT")
    pre_bridge_selection = edge_snapshot(obj)
    bridge_op = "bpy.ops.mesh.bridge_edge_loops"
    bridge_result = call("bpy.ops.mesh.bridge_edge_loops", "R6-05 bridge edge loops", use_merge=False)
    bpy.ops.object.mode_set(mode="OBJECT")
    obj.data.update(calc_edges=True)
    after = edge_snapshot(obj)
    after_signature = native_channel.state_signature(obj) if native_channel is not None else edit_state_signature(obj)
    render(scene, OUT / "after.png")

    added_faces = after["face_count"] - before["face_count"]
    selection_expected = list(range(2 * n))
    selection_actual = sorted(set(pre_bridge_selection["selected_edges"]))
    selection_exact = selection_actual == selection_expected and upper_selection_exact
    channel_readback_consistent = (bridge_result.get("post") == after_signature if isinstance(bridge_result, dict) and "post" in bridge_result else True)
    normals_consistent = all(p.normal.length > 0.99 for p in obj.data.polygons)

    # Negative control: bridge with no selected loops must not alter topology.
    neg_obj, _ = loop_mesh(n)
    bpy.context.view_layer.objects.active = neg_obj
    for selected_obj in bpy.context.selected_objects:
        selected_obj.select_set(False)
    neg_obj.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="DESELECT")
    negative_bridge_record = call("bpy.ops.mesh.bridge_edge_loops", "R6-05 negative: no selected edges", use_merge=False)
    bpy.ops.object.mode_set(mode="OBJECT")
    negative_after = edge_snapshot(neg_obj)
    negative_ok = negative_after["face_count"] == 2 and negative_after["open_edges"] == 16
    bpy.data.objects.remove(neg_obj, do_unlink=True)

    report = {
        "schema": "v9_r6_05_g4_mesh_edit.v1",
        "status": "DONE" if selection_exact and max_displacement_error <= 1e-5 and added_faces == n and after["open_edges"] == 0 and after["nonmanifold_edges"] == 0 and normals_consistent and channel_readback_consistent and negative_ok else "FAIL",
        "task_id": "R6-05",
        "path": "C2",
        "operators": [
            {"id": "bpy.ops.mesh.select_mode", "parameters": {"type": "EDGE"}},
            {"id": move_op, "parameters": {"value": [0.0, 0.0, delta], "orient_type": "GLOBAL"}, "channel_record": move_record},
            {"id": bridge_op, "parameters": {"use_merge": False}, "channel_record": bridge_result},
        ],
        "before": before,
        "selection": {"expected_edges": selection_expected, "actual_edges": selection_actual, "exact": selection_exact, "upper_loop_expected": upper_edges, "upper_loop_actual": upper_selection, "upper_loop_exact": upper_selection_exact},
        "move": {"axis": "Z", "delta": delta, "moved_vertices": moved_vertices, "max_error": max_displacement_error},
        "bridge": {"result": str(bridge_result), "added_faces": added_faces, "expected_added_faces": n, "open_edges": after["open_edges"], "nonmanifold_edges": after["nonmanifold_edges"], "normals_consistent": normals_consistent},
        "negative_control": {"condition": "bridge with zero selected edges", "channel_record": negative_bridge_record, "after": negative_after, "unchanged_as_expected": negative_ok},
        "after": after,
        "after_signature": after_signature,
        "channel_readback_consistent": channel_readback_consistent,
        "images": {"before": "before.png", "after": "after.png"},
        "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 2),
    }
    (OUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("R6_05_RESULT=" + json.dumps(report, sort_keys=True))
    assert report["status"] == "DONE", report


if __name__ == "__main__":
    main()
