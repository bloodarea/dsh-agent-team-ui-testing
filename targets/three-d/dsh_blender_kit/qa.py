"""World-space bounds, placement and deterministic mesh/scene QA helpers."""

from math import isfinite
from numbers import Real

import numpy as np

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


def bvh_intersection_report(mesh_a, mesh_b, *, frames=None, tolerance_mm=0.0,
                            use_evaluated=True, max_intersecting_pairs=0,
                            min_signed_distance_mm=None, max_negative_vertices=None):
    """Assertable world-space mesh-pair metrics, independent of AABB relations.

    A is the reference body; B is the query garment. Returns all collision
    metrics plus ``ok`` and ``checks``. ``passed`` retains the collision
    primitive's strict zero-pair semantics; ``ok`` evaluates the caller's bounds.
    Default minimum gap is -tolerance_mm. For MASK skin use zero pairs; a shell
    bending check may set minimum to -2.0 mm. Deep SELF collision is a separate
    measurement; this function does not claim to prove cape self-clearance.
    Open reference surfaces carry a warning: signed normals are local only.
    """
    from .cloth_collision import bvh_between_meshes

    for value, name in ((max_intersecting_pairs, "max_intersecting_pairs"),
                        (max_negative_vertices, "max_negative_vertices")):
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            raise ValueError(name + " must be a non-negative integer")
    if max_intersecting_pairs is None:
        raise ValueError("max_intersecting_pairs must be a non-negative integer")
    if min_signed_distance_mm is not None:
        min_signed_distance_mm = float(min_signed_distance_mm)
        if not isfinite(min_signed_distance_mm):
            raise ValueError("min_signed_distance_mm must be finite")
    result = bvh_between_meshes(mesh_a, mesh_b, frames=frames,
                               tolerance_mm=tolerance_mm, use_evaluated=use_evaluated)
    minimum = -result["toleranceMm"] if min_signed_distance_mm is None else min_signed_distance_mm
    checks = {"intersectingPairs": result["intersectingPairs"] <= max_intersecting_pairs,
              "minSignedDistanceMm": result["minSignedDistanceMm"] >= minimum}
    if max_negative_vertices is not None:
        checks["negativeVertices"] = result["negativeVertices"] <= max_negative_vertices
    return {**result, "ok": all(checks.values()), "checks": checks,
            "thresholds": {"maxIntersectingPairs": max_intersecting_pairs,
                           "minSignedDistanceMm": minimum,
                           "maxNegativeVertices": max_negative_vertices}}


# Bounded, streaming self QA: no N-by-N pair matrix or silent partial reports.
_SELF_MAX_TRIANGLES = 100_000
_SELF_MAX_VERTICES = 300_000
_SELF_MAX_BVH_VISITS = 250_000
_SELF_MAX_CANDIDATES = 250_000
_SELF_MAX_NARROW_PHASE = 50_000


def _self_nonnegative(value, name):
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError) as error:
        raise ValueError(name + " must be finite and non-negative") from error
    if isinstance(value, (bool, np.bool_)) or not isfinite(result) or result < 0:
        raise ValueError(name + " must be finite and non-negative")
    return result


def _self_aabb_pairs(low, high, epsilon):
    """Stream unique unordered triangle candidates from a median AABB tree."""
    centers = (low + high) * 0.5

    def build(ids):
        lo, hi = low[ids].min(axis=0), high[ids].max(axis=0)
        if len(ids) <= 8:
            return lo, hi, ids, None, None, len(ids)
        axis = int(np.argmax(np.ptp(centers[ids], axis=0)))
        middle = len(ids) // 2
        ids = ids[np.argpartition(centers[ids, axis], middle)]
        return lo, hi, None, build(ids[:middle]), build(ids[middle:]), len(ids)

    root = build(np.arange(len(low)))
    stack = [(root, root)]
    visits = 0
    while stack:
        visits += 1
        if visits > _SELF_MAX_BVH_VISITS:
            raise RuntimeError("self-collision BVH traversal budget exceeded (%d)" % _SELF_MAX_BVH_VISITS)
        a, b = stack.pop()
        if np.any(a[0] > b[1] + epsilon) or np.any(b[0] > a[1] + epsilon):
            continue
        if a[2] is not None and b[2] is not None:
            for i in a[2]:
                matches = b[2][np.all(low[b[2]] <= high[i] + epsilon, axis=1)
                               & np.all(high[b[2]] >= low[i] - epsilon, axis=1)]
                for j in matches:
                    if a is b and i >= j:
                        continue
                    yield (int(i), int(j)) if i < j else (int(j), int(i))
        elif a is b:
            stack.extend(((a[3], a[3]), (a[3], a[4]), (a[4], a[4])))
        elif a[2] is None and (b[2] is not None or a[5] >= b[5]):
            stack.extend(((a[3], b), (a[4], b)))
        else:
            stack.extend(((a, b[3]), (a, b[4])))


def _self_triangle_depth(a, b, edges_a, edges_b, normal_a, normal_b, epsilon):
    """SAT minimum translation distance in metres; None means disjoint.

    The facet normals of the triangles' Minkowski difference are their face
    normals and edge cross products. In-plane edge normals also separate
    coplanar triangles. Projected interval *escape displacement* is used, not
    interval intersection length (the latter is always zero on a face normal).
    """
    axes = np.concatenate((np.array((normal_a, normal_b)),
                           np.cross(edges_a[:, None, :], edges_b[None, :, :]).reshape(-1, 3),
                           np.cross(normal_a, edges_a), np.cross(normal_b, edges_b)))
    lengths = np.linalg.norm(axes, axis=1)
    axes = axes[lengths > 1e-12] / lengths[lengths > 1e-12, None]
    # Center before projection to reduce cancellation for translated objects.
    origin = a[0] * 0.5 + b[0] * 0.5
    pa, pb = (a - origin) @ axes.T, (b - origin) @ axes.T
    escape = np.minimum(pa.max(axis=0) - pb.min(axis=0),
                        pb.max(axis=0) - pa.min(axis=0))
    if np.any(escape < -epsilon):
        return None
    depth = float(escape.min())
    return depth if depth > epsilon else 0.0


def _self_topology_warnings(triangles):
    """Inspect edge incidence and vertex fans without quadratic fan expansion."""
    edges, incident = {}, {}
    for index, face in enumerate(triangles):
        for vertex in face:
            incident.setdefault(int(vertex), set()).add(index)
        for u, v in zip(face, np.roll(face, -1)):
            edges.setdefault(tuple(sorted((int(u), int(v)))), []).append(index)
    boundary = sum(len(linked) == 1 for linked in edges.values())
    nonmanifold = sum(len(linked) > 2 for linked in edges.values())
    # Triangle links around each vertex; each manifold edge contributes once.
    fans = {vertex: {} for vertex in incident}
    for (u, v), linked in edges.items():
        if len(linked) == 2:
            for vertex in (u, v):
                a, b = linked
                fans[vertex].setdefault(a, []).append(b)
                fans[vertex].setdefault(b, []).append(a)
    bad_fans = 0
    for vertex, linked in incident.items():
        remaining = set(linked)
        stack = [remaining.pop()]
        while stack:
            for other in fans[vertex].get(stack.pop(), ()):
                if other in remaining:
                    remaining.remove(other)
                    stack.append(other)
        bad_fans += bool(remaining)
    warnings = []
    if boundary:
        warnings.append("Open shell: %d boundary edges; depth is local triangle separation, not solid-inside depth" % boundary)
    if nonmanifold or bad_fans:
        warnings.append("Non-manifold topology: %d edges with >2 faces; %d disconnected vertex fans" % (nonmanifold, bad_fans))
    return warnings


def self_intersection_report(vertices, faces, *, polygon_ids=None,
                             tolerance_mm=0.0, deep_threshold_mm=2.0):
    """Pure NumPy self-collision core for world-metre vertices and triangles.

    ``faces`` must be a non-empty integer (T,3) triangulation; optional integer
    ``polygon_ids`` groups its triangles into original polygons. Polygon vertex
    sets are the union of ALL constituent triangle indices. Nonadjacent means
    different polygon IDs with disjoint vertex-index sets; shared edges AND
    shared vertices are excluded, including contacts within a vertex fan.
    Second-order neighbors with no shared vertex remain eligible: a 180-degree
    fold can make them really cross. Equal coordinates with different vertex
    IDs do not imply adjacency. Intersections within an excluded polygon pair
    (even away from its shared vertex) are deliberately outside this metric.

    Depth is the minimum rigid translation separating two FINITE triangles,
    computed from normalized SAT axes, independent of winding. It is not a
    face-center gap or a sampled-vertex signed distance. Coplanar or tangential
    contacts have zero depth. A polygon-pair depth is the MAXIMUM of its local
    intersecting triangle-pair depths, never a minimum across the whole sheet.
    ``deepPenetratingPairs`` counts unique original polygon pairs containing a
    local triangle pair deeper than the threshold; ``localTriangleDeepPairs``
    reports the triangle count. ``maxLocalTrianglePenetrationMm`` is the explicit
    local-depth field, aliased as ``maxPenetrationMm`` for the report interface.
    BOTH use POSITIVE penetration, the OPPOSITE sign of the negative penetration
    in ``bvh_intersection_report.minSignedDistanceMm``. No intersection => 0.

    The 2.0 mm default comes from contract section 5.4: cape deep SELF crossings
    (>2.0 mm) must be zero; micron-scale shallow crease contacts alone do not
    fail ``ok``. ``checks``/``ok`` assert deepPenetratingPairs==0; ``passed`` is
    the stricter zero-selfIntersectingPairs condition. tolerance_mm classifies
    the diagnostic ``aboveTolerancePairs`` only: it does not inflate geometry,
    change the deep threshold, or erase an intersection. Strict comparisons
    allow only the reported numerical epsilon, not a user-supplied slack.

    This measures LOCAL PAIR-LEVEL translational penetration, NOT whole-cape
    displacement, overlap volume, a globally deepest inside point, or cloth
    thickness. It depends on triangulation: finely tessellated sheets that have
    crossed by centimetres may have only shallow local pairs. Zero deep pairs
    certifies THIS local criterion only, not global untangling/self-clearance.
    It does not detect topology tears, excluded adjacent-face foldovers, or
    collisions between unsampled animation frames, and does not replace visual
    judgment. Non-manifold/open shells and adjacency limits are warned about.

    A median AABB tree streams candidates, then SAT handles eligible pairs.
    Typical build/traversal is O(T log T + K), memory O(V + T + P), where K is
    the visited candidate pairs and P the stored intersecting polygon pairs.
    Dense overlap has O(T**2) worst-case work: even 10,000 coincident faces is
    unacceptable. Hard limits per sample: 300,000 vertices, 100,000 triangles,
    250,000 BVH node-pair visits, 250,000 AABB candidate pairs and 50,000
    nonadjacent SAT tests. The visit budget also limits work when many node
    bounds overlap but individual triangle boxes do not. Exceeding ANY budget
    raises RuntimeError, never a truncated/false-pass report. Large sparse
    meshes are allowed; a dense ~700-face mesh can exceed the work budget.
    """
    tolerance_mm = _self_nonnegative(tolerance_mm, "tolerance_mm")
    deep_threshold_mm = _self_nonnegative(deep_threshold_mm, "deep_threshold_mm")
    try:
        vertex_count = len(vertices)
    except TypeError as error:
        raise ValueError("requires a finite vertex array") from error
    if vertex_count > _SELF_MAX_VERTICES:
        raise RuntimeError("self-collision vertex budget exceeded (%d)" % _SELF_MAX_VERTICES)
    try:
        vertices = np.asarray(vertices, dtype=float)
        faces = np.asarray(faces)
    except (ValueError, TypeError, OverflowError) as error:
        raise ValueError("requires finite vertices and integer triangle faces") from error
    if (vertices.ndim != 2 or vertices.shape[1] != 3 or not len(vertices)
            or not np.isfinite(vertices).all() or faces.ndim != 2
            or faces.shape[1] != 3 or not len(faces)
            or faces.dtype.kind not in "iu" or faces.min() < 0 or faces.max() >= len(vertices)):
        raise ValueError("requires finite vertices and non-empty valid integer triangles")
    if len(faces) > _SELF_MAX_TRIANGLES:
        raise RuntimeError("self-collision triangle budget exceeded (%d)" % _SELF_MAX_TRIANGLES)
    if polygon_ids is None:
        polygon_ids = np.arange(len(faces))
    else:
        polygon_ids = np.asarray(polygon_ids)
        if (polygon_ids.shape != (len(faces),) or polygon_ids.dtype.kind not in "iu"
                or polygon_ids.min() < 0):
            raise ValueError("polygon_ids must be non-negative integers, one per triangle")
    # The entire original polygon defines adjacency, not just a tessellated ear.
    polygon_vertices = {}
    for index, face in zip(polygon_ids, faces):
        polygon_vertices.setdefault(int(index), set()).update(map(int, face))
    points = vertices - vertices[0]
    triangles = points[faces]
    edges = np.roll(triangles, -1, axis=1) - triangles
    lengths = np.linalg.norm(edges, axis=2)
    normals = np.cross(edges[:, 0], -edges[:, 2])
    areas = np.linalg.norm(normals, axis=1)
    scale = float(np.ptp(points, axis=0).max())
    epsilon = max(1e-12, float(scale * np.finfo(float).eps * 64))
    if (np.any(lengths <= epsilon)
            or np.any(areas <= epsilon * lengths.max(axis=1))):
        raise ValueError("self-collision mesh contains degenerate or numerically unresolved triangles")
    edges /= lengths[:, :, None]
    normals /= areas[:, None]
    warnings = _self_topology_warnings(faces)
    warnings.extend([
        "Adjacency excludes whole polygon pairs sharing ANY vertex index; adjacent foldovers are not measured; second-order disjoint pairs are tested",
        "Depth is local triangle-pair SAT translation and tessellation-dependent; zero deep pairs does not prove globally untangled cloth",
    ])
    depths = {}
    candidates = narrow = triangle_pairs = triangle_deep = 0
    low, high = triangles.min(axis=1), triangles.max(axis=1)
    for i, j in _self_aabb_pairs(low, high, epsilon):
        candidates += 1
        if candidates > _SELF_MAX_CANDIDATES:
            raise RuntimeError("self-collision AABB candidate budget exceeded (%d)" % _SELF_MAX_CANDIDATES)
        p, q = int(polygon_ids[i]), int(polygon_ids[j])
        if p == q or not polygon_vertices[p].isdisjoint(polygon_vertices[q]):
            continue
        narrow += 1
        if narrow > _SELF_MAX_NARROW_PHASE:
            raise RuntimeError("self-collision SAT test budget exceeded (%d)" % _SELF_MAX_NARROW_PHASE)
        depth = _self_triangle_depth(triangles[i], triangles[j], edges[i], edges[j],
                                     normals[i], normals[j], epsilon)
        if depth is None:
            continue
        triangle_pairs += 1
        depth_mm = depth * 1000.0
        triangle_deep += depth_mm > deep_threshold_mm + epsilon * 1000
        key = (min(p, q), max(p, q))
        depths[key] = max(depths.get(key, 0.0), depth_mm)
    maximum = max(depths.values(), default=0.0)
    deep = sum(value > deep_threshold_mm + epsilon * 1000 for value in depths.values())
    checks = {"deepPenetratingPairs": deep == 0}
    return {"selfIntersectingPairs": len(depths), "deepPenetratingPairs": deep,
            "maxPenetrationMm": maximum, "maxLocalTrianglePenetrationMm": maximum,
            "localTriangleIntersectingPairs": triangle_pairs,
            "localTriangleDeepPairs": int(triangle_deep),
            "aboveTolerancePairs": sum(value > tolerance_mm + epsilon * 1000 for value in depths.values()),
            "toleranceMm": tolerance_mm, "deepThresholdMm": deep_threshold_mm,
            "numericalEpsilonMm": epsilon * 1000,
            "passed": not depths, "ok": all(checks.values()), "checks": checks,
            "depthScope": "local-triangle-pair-sat; polygon-pair-max",
            "depthSign": "positive-penetration (opposite of signed mesh-pair gap)",
            "warnings": warnings,
            "stats": {"triangles": len(faces), "polygons": len(polygon_vertices),
                      "aabbCandidatePairs": candidates, "narrowPhasePairs": narrow}}


def bvh_self_intersection_report(mesh_obj, *, frames=None, tolerance_mm=0.0,
                                 deep_threshold_mm=2.0, use_evaluated=True):
    """Assert cape deep SELF collisions using evaluated world-space triangles.

    Contract section 5.4's separate SELF requirement is covered by
    ``bvh_self_intersection_report``; ``bvh_intersection_report`` still measures
    body/garment collisions only. Nonadjacent = DIFFERENT original polygons
    whose vertex-index sets are disjoint. Shared edge OR shared vertex excludes
    the entire pair to remove natural face-fan contacts. Second-order disjoint
    neighbors are NOT excluded: 180-degree folds can make them truly cross.
    Duplicate coordinates do not weld topology; adjacency is by vertex INDEX.

    Depth is LOCAL PAIR-LEVEL SAT minimum translation separating two finite
    triangles, not centroid distance or a sampled deepest vertex. Polygon pairs
    are deduplicated; their depth is the MAX local triangle depth, not whole
    sheet depth. ``deepPenetratingPairs`` counts polygon pairs containing a
    triangle pair deeper than deep_threshold_mm. ``localTriangleDeepPairs`` and
    ``maxLocalTrianglePenetrationMm`` explicitly expose the local measurement.
    ``maxPenetrationMm`` aliases the latter: POSITIVE means penetration, the
    OPPOSITE sign of ``bvh_intersection_report.minSignedDistanceMm``. Contact is
    zero. This winding-independent metric avoids arbitrary vertex sampling.

    deep_threshold_mm=2.0 comes from contract section 5.4: cape self deep
    crossings >2.0 mm must be zero; micron-scale shallow crease contacts alone
    do not fail ``ok``. checks/ok assert deepPenetratingPairs==0; passed retains
    strict zero-pair semantics. tolerance_mm only classifies aboveTolerancePairs
    and never changes the deep threshold or geometric intersection counts.

    LIMIT: this is tessellation-dependent LOCAL translation, NOT global sheet
    intrusion depth/volume or thickness. Fine triangles may report <2 mm after
    a sheet crossed by centimetres. A pass certifies the stated local pair
    criterion only. It measures neither tears nor excluded adjacent foldovers,
    and cannot replace visual judgment or prove global untangling. Open shells,
    non-manifold fans, and adjacency limitations produce warnings. See the pure
    ``self_intersection_report`` core for the precise numerical definition.

    Pure NumPy BVH (AABB median tree) streams candidates, then exact SAT tests:
    typical O(T log T + K) work, O(V + T + P) memory, worst-case O(T**2) work
    for dense overlap. Per-frame budgets: 300,000 vertices, 100,000 triangles,
    250,000 BVH node-pair visits, 250,000 AABB candidates and 50,000 SAT tests.
    Exceeding ANY budget raises RuntimeError; no silently incomplete pass.
    A sparse 10,000-face mesh can be practical; coincident 10,000-face meshes
    cannot. The node-visit limit also bounds pathological BVH traversal.

    frames=None samples current frame/subframe; otherwise 1..250 integer frames
    are sampled and each count/depth aggregates by MAX, checks by ALL. This is
    not swept/continuous collision detection. Frame AND subframe are restored
    on failure. Evaluated meshes use to_mesh()/to_mesh_clear() in finally;
    evaluation failures propagate without fallback. World coordinates are
    metres, independent of scene.unit_settings.scale_length.
    """
    tolerance_mm = _self_nonnegative(tolerance_mm, "tolerance_mm")
    deep_threshold_mm = _self_nonnegative(deep_threshold_mm, "deep_threshold_mm")
    if getattr(mesh_obj, "type", None) != "MESH":
        raise ValueError("requires a mesh object")
    if not isinstance(use_evaluated, bool):
        raise ValueError("use_evaluated must be bool")
    if frames is not None:
        frames = list(frames)
        if (not frames or len(frames) > 250
                or any(isinstance(f, bool) or not isinstance(f, int) for f in frames)):
            raise ValueError("frames must contain 1..250 integer frames")
    import bpy

    scene = bpy.context.scene
    original, subframe = scene.frame_current, scene.frame_subframe
    samples = []
    try:
        for frame in frames if frames is not None else [original]:
            if frames is not None:
                scene.frame_set(frame)
            bpy.context.view_layer.update()
            graph = bpy.context.evaluated_depsgraph_get() if use_evaluated else None
            owner = mesh_obj.evaluated_get(graph) if use_evaluated else mesh_obj
            mesh = owner.to_mesh() if use_evaluated else owner.data
            try:
                if len(mesh.vertices) > _SELF_MAX_VERTICES:
                    raise RuntimeError("self-collision vertex budget exceeded (%d)" % _SELF_MAX_VERTICES)
                mesh.calc_loop_triangles()
                if len(mesh.loop_triangles) > _SELF_MAX_TRIANGLES:
                    raise RuntimeError("self-collision triangle budget exceeded (%d)" % _SELF_MAX_TRIANGLES)
                vertices = [tuple(owner.matrix_world @ vertex.co) for vertex in mesh.vertices]
                triangles = [tuple(face.vertices) for face in mesh.loop_triangles]
                ids = [face.polygon_index for face in mesh.loop_triangles]
                sample = self_intersection_report(vertices, triangles, polygon_ids=ids,
                                                   tolerance_mm=tolerance_mm,
                                                   deep_threshold_mm=deep_threshold_mm)
            finally:
                if use_evaluated:
                    owner.to_mesh_clear()
            sample.update(frame=frame, subframe=scene.frame_subframe,
                          use_evaluated=use_evaluated)
            samples.append(sample)
    finally:
        if frames is not None:
            scene.frame_set(original, subframe=subframe)
            bpy.context.view_layer.update()
    result = {key: max(sample[key] for sample in samples) for key in (
        "selfIntersectingPairs", "deepPenetratingPairs", "maxPenetrationMm",
        "maxLocalTrianglePenetrationMm", "localTriangleIntersectingPairs",
        "localTriangleDeepPairs", "aboveTolerancePairs", "numericalEpsilonMm")}
    checks = {"deepPenetratingPairs": all(sample["checks"]["deepPenetratingPairs"] for sample in samples)}
    return {**result, "mesh": mesh_obj.name, "frames": samples,
            "toleranceMm": tolerance_mm, "deepThresholdMm": deep_threshold_mm,
            "use_evaluated": use_evaluated,
            "passed": all(sample["passed"] for sample in samples),
            "ok": all(checks.values()), "checks": checks,
            "thresholds": {"maxDeepPenetratingPairs": 0, "deepThresholdMm": deep_threshold_mm},
            "depthScope": "local-triangle-pair-sat; polygon-pair-max",
            "depthSign": "positive-penetration (opposite of signed mesh-pair gap)",
            "warnings": sorted({warning for sample in samples for warning in sample["warnings"]})}
