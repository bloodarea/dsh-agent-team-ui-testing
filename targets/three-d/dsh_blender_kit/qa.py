"""World-space bounds, placement and deterministic mesh/scene QA helpers."""

from math import isfinite
from numbers import Real

from ._context import positive


def _bounds(points):
    """Pure Python AABB used by world_bbox; all values are finite floats."""
    points = [tuple(float(value) for value in point) for point in points]
    if not points or any(len(point) != 3 or not all(map(isfinite, point)) for point in points):
        raise ValueError("Bounding-box points must be finite 3D coordinates")
    low = [min(point[axis] for point in points) for axis in range(3)]
    high = [max(point[axis] for point in points) for axis in range(3)]
    return {"min": low, "max": high,
            "center": [(a + b) / 2 for a, b in zip(low, high)],
            "dimensions": [b - a for a, b in zip(low, high)]}


def world_bbox(obj):
    """Return min/max/center/dimensions as float lists in world-space metres.

    Each local bound_box corner is multiplied by matrix_world, preserving
    rotation, non-uniform scale, reflection and parenting. For objects without
    geometry bounds (e.g. empties), return a zero-size box at the world origin
    of that object. Call view_layer.update() after deferred transform edits.
    """
    from mathutils import Vector

    corners = list(obj.bound_box)
    if not corners or all(tuple(corner) == (-1, -1, -1) for corner in corners):
        corners = [(0.0, 0.0, 0.0)]
    return _bounds(obj.matrix_world @ Vector(corner) for corner in corners)


def place_on(obj, target_or_z=None, offset=0):
    """Move obj vertically so its world AABB bottom touches a target; return obj.

    target_or_z accepts a float Z plane, an object (its world AABB top), or
    None (the z=0 plane). offset is the additional world-space vertical gap.
    Parenting is respected by changing matrix_world rather than local Z.
    """
    import bpy

    offset = float(offset)
    if not isfinite(offset):
        raise ValueError("offset must be finite")
    bpy.context.view_layer.update()
    if target_or_z is None:
        z = 0.0
    elif isinstance(target_or_z, Real):
        z = float(target_or_z)
    else:
        if target_or_z == obj:
            raise ValueError("An object cannot be placed on itself")
        z = world_bbox(target_or_z)["max"][2]
    if not isfinite(z):
        raise ValueError("Target Z must be finite")
    matrix = obj.matrix_world.copy()
    matrix.translation.z += z + offset - world_bbox(obj)["min"][2]
    obj.matrix_world = matrix
    bpy.context.view_layer.update()
    return obj


def check_grounded(obj, z=0.0, tolerance=0.002):
    """Report whether the world AABB bottom is within tolerance of plane z."""
    tolerance = positive(tolerance, "tolerance", zero=True)
    z = float(z)
    if not isfinite(z):
        raise ValueError("z must be finite")
    minimum = world_bbox(obj)["min"][2]
    gap = minimum - z
    return {"ok": abs(gap) <= tolerance, "minZ": minimum, "gap": gap}


def overlaps(a, b, tolerance=0.0):
    """Report positive-volume world AABB overlap, with penetration tolerance.

    axes[i] is true when penetration on that axis exceeds tolerance. Merely
    touching is not overlap. volume is the actual intersection volume in m³
    (before tolerance); this is a broad-phase AABB test, not mesh collision.
    """
    tolerance = positive(tolerance, "tolerance", zero=True)
    first, second = world_bbox(a), world_bbox(b)
    depths = [min(first["max"][i], second["max"][i]) -
              max(first["min"][i], second["min"][i]) for i in range(3)]
    axes = [depth > tolerance for depth in depths]
    volume = max(depths[0], 0.0) * max(depths[1], 0.0) * max(depths[2], 0.0)
    return {"overlap": all(axes), "volume": float(volume), "axes": axes}


def recalc_normals_outside(obj):
    """Recalculate consistent outward normals using BMesh; return obj."""
    import bmesh

    if obj.type != "MESH" or obj.mode != "OBJECT":
        raise ValueError("Normals repair requires a mesh in OBJECT mode")
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()
    return obj


def check_manifold(obj):
    """Return manifold/boundary/wire edge counts and disconnected components.

    Closed-volume manifoldness requires every edge to have two incident faces
    and no isolated vertices; this does not prove absence of self-intersection.
    """
    import bmesh

    if obj.type != "MESH" or obj.mode != "OBJECT":
        raise ValueError("Topology QA requires a mesh in OBJECT mode")
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        non_manifold = sum(not edge.is_manifold for edge in bm.edges)
        boundary = sum(edge.is_boundary for edge in bm.edges)
        wire = sum(edge.is_wire for edge in bm.edges)
        isolated = sum(not vertex.link_edges for vertex in bm.verts)
        non_manifold_vertices = sum(not vertex.is_manifold for vertex in bm.verts)
        remaining = set(bm.verts)
        parts = 0
        while remaining:
            parts += 1
            stack = [remaining.pop()]
            while stack:
                vertex = stack.pop()
                for edge in vertex.link_edges:
                    other = edge.other_vert(vertex)
                    if other in remaining:
                        remaining.remove(other)
                        stack.append(other)
        return {"isManifold": bool(bm.faces) and non_manifold == 0 and non_manifold_vertices == 0,
                "nonManifoldEdges": non_manifold, "nonManifoldVertices": non_manifold_vertices,
                "boundaryEdges": boundary,
                "wireEdges": wire, "isolatedVertices": isolated, "looseParts": parts}
    finally:
        bm.free()


def scene_stats(scene=None, *, evaluated=False):
    """Return object/mesh/vertex/edge/face/triangle counts (optionally evaluated)."""
    import bpy

    scene = scene if scene is not None else bpy.context.scene
    depsgraph = bpy.context.evaluated_depsgraph_get() if evaluated else None
    stats = {"objects": len(scene.objects), "meshes": 0, "vertices": 0,
             "edges": 0, "faces": 0, "triangles": 0}
    for obj in scene.objects:
        if obj.type != "MESH":
            continue
        stats["meshes"] += 1
        evaluated_obj = obj.evaluated_get(depsgraph) if evaluated else None
        mesh = evaluated_obj.to_mesh() if evaluated else obj.data
        try:
            mesh.calc_loop_triangles()
            stats["vertices"] += len(mesh.vertices)
            stats["edges"] += len(mesh.edges)
            stats["faces"] += len(mesh.polygons)
            stats["triangles"] += len(mesh.loop_triangles)
        finally:
            if evaluated_obj is not None:
                evaluated_obj.to_mesh_clear()
    return stats


def check_external_images(obj):
    """Report missing or empty image-texture datablocks referenced by materials.

    This only inspects Blender datablocks and in-memory load state; it never
    opens a path. Returns ``ok``, ``checked`` and a detailed ``missingImages`` list.
    """
    missing = []
    checked = 0
    for slot_index, slot in enumerate(getattr(obj, "material_slots", ())):
        material = getattr(slot, "material", None)
        if material is None or not getattr(material, "use_nodes", False):
            continue
        tree = getattr(material, "node_tree", None)
        if tree is None:
            continue
        for node in tree.nodes:
            if getattr(node, "type", None) != "TEX_IMAGE" and getattr(node, "bl_idname", None) != "ShaderNodeTexImage":
                continue
            checked += 1
            image = getattr(node, "image", None)
            issue = None
            if image is None:
                issue = "empty_image"
                image_name = None
            else:
                image_name = getattr(image, "name", None)
                source = getattr(image, "source", "FILE")
                packed = getattr(image, "packed_file", None)
                missing_state = bool(getattr(image, "is_missing", False))
                if source == "FILE" and (missing_state or
                                          (not getattr(image, "has_data", False) and packed is None)):
                    issue = "missing_or_unloaded_external_image"
            if issue:
                missing.append({"material": material.name, "slotIndex": slot_index,
                                "node": getattr(node, "name", ""), "image": image_name,
                                "issue": issue})
    return {"ok": not missing, "checked": checked, "missingImages": missing}


def check_connectivity(parts, links, tolerance=0.02):
    """Check declared assembly support/contact/containment edges and graph connectivity.

    ``parts`` is an iterable of objects with unique names. ``links`` contains
    ``(source, target)`` pairs (AABB contact) or mappings with ``source``,
    ``target`` and optional ``relation`` (``contact``, ``supports`` or
    ``contains``). ``supports`` means source supports target from below;
    ``contains`` means the target bounds lie inside the source bounds.
    """
    tolerance = positive(tolerance, "tolerance", zero=True)
    part_list = list(parts)
    lookup = {getattr(part, "name", str(index)): part for index, part in enumerate(part_list)}
    if len(lookup) != len(part_list):
        raise ValueError("parts must have unique names")
    graph = {name: set() for name in lookup}
    results = []

    def endpoint(value):
        if isinstance(value, str):
            return value if value in lookup else None
        name = getattr(value, "name", None)
        return name if name in lookup and lookup[name] is value else None

    def bounds_contact(first, second):
        a, b = world_bbox(first), world_bbox(second)
        gaps = [max(a["min"][i] - b["max"][i], b["min"][i] - a["max"][i], 0.0)
                for i in range(3)]
        return max(gaps) <= tolerance

    for raw in links:
        if isinstance(raw, dict):
            source = endpoint(raw.get("source", raw.get("parent", raw.get("from"))))
            target = endpoint(raw.get("target", raw.get("child", raw.get("to"))))
            relation = str(raw.get("relation", "contact")).lower()
        elif isinstance(raw, (list, tuple)) and len(raw) in (2, 3):
            source, target = endpoint(raw[0]), endpoint(raw[1])
            relation = str(raw[2]).lower() if len(raw) == 3 else "contact"
        else:
            raise ValueError("each link must be a pair or a link mapping")
        ok = False
        reason = "unknown_endpoint"
        if source and target and relation in {"contact", "supports", "contains"}:
            a, b = world_bbox(lookup[source]), world_bbox(lookup[target])
            if relation == "contains":
                ok = all(a["min"][i] - tolerance <= b["min"][i]
                         and b["max"][i] <= a["max"][i] + tolerance for i in range(3))
                reason = "contained" if ok else "target_outside_source"
            elif relation == "supports":
                vertical_gap = abs(b["min"][2] - a["max"][2])
                horizontal = all(min(a["max"][i], b["max"][i])
                                 - max(a["min"][i], b["min"][i]) > 0 for i in (0, 1))
                ok = vertical_gap <= tolerance and horizontal
                reason = "supported" if ok else "unsupported_or_floating"
            else:
                ok = bounds_contact(lookup[source], lookup[target])
                reason = "touching_or_overlapping" if ok else "separated"
            if ok:
                graph[source].add(target)
                graph[target].add(source)
        elif relation not in {"contact", "supports", "contains"}:
            reason = "unknown_relation"
        results.append({"source": source, "target": target, "relation": relation,
                        "ok": bool(ok), "reason": reason})

    remaining = set(graph)
    components = []
    while remaining:
        root = remaining.pop()
        component = {root}
        stack = [root]
        while stack:
            current = stack.pop()
            for neighbor in graph[current] & remaining:
                remaining.remove(neighbor)
                component.add(neighbor)
                stack.append(neighbor)
        components.append(component)
    connected = bool(part_list) and len(components) <= 1
    return {"ok": connected and all(item["ok"] for item in results),
            "connected": connected, "componentCount": len(components),
            "floatingParts": sorted(name for name, neighbors in graph.items() if not neighbors),
            "linkResults": results}
