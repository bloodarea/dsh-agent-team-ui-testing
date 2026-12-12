"""Garment masking, weight transfer and evaluated world-space mesh QA.

Blender is imported only inside functions. Distances are world metres internally.
"""

from math import isfinite
import numpy as np

__all__ = [
    "build_occluded_vertex_group", "apply_mask_modifier",
    "transfer_weights_corrective_smooth", "bvh_between_meshes",
]


def _nonnegative(value, name):
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(name + " must be finite and non-negative") from error
    if not isfinite(value) or value < 0:
        raise ValueError(name + " must be finite and non-negative")
    return value


def _mesh_object(obj):
    if getattr(obj, "type", None) != "MESH":
        raise ValueError("requires a mesh object")
    return obj


def _closest_triangle(point, triangle):
    """Exact closest point, including edge/vertex Voronoi regions (offline oracle)."""
    p, tri = np.asarray(point, dtype=float), np.asarray(triangle, dtype=float)
    a, b, c = tri
    ab, ac = b - a, c - a
    normal = np.cross(ab, ac)
    norm2 = float(normal @ normal)
    candidates = []
    if norm2 > 1e-28:
        projected = p - normal * float((p - a) @ normal) / norm2
        v = projected - a
        d00, d01, d11 = float(ab @ ab), float(ab @ ac), float(ac @ ac)
        denominator = d00 * d11 - d01 * d01
        if denominator > 1e-28:
            u = (d11 * float(v @ ab) - d01 * float(v @ ac)) / denominator
            w = (d00 * float(v @ ac) - d01 * float(v @ ab)) / denominator
            if u >= -1e-12 and w >= -1e-12 and u + w <= 1 + 1e-12:
                candidates.append(projected)
    for start, end in ((a, b), (b, c), (c, a)):
        edge = end - start
        length2 = float(edge @ edge)
        t = np.clip(float((p - start) @ edge) / length2, 0, 1) if length2 else 0
        candidates.append(start + t * edge)
    return min(candidates, key=lambda q: float((q - p) @ (q - p)))


def _ray_triangle(origin, direction, triangle):
    """Positive ray parameter, or None; accepts hits on shared edges."""
    a, b, c = np.asarray(triangle, dtype=float)
    origin, direction = np.asarray(origin, dtype=float), np.asarray(direction, dtype=float)
    edge1, edge2 = b - a, c - a
    h = np.cross(direction, edge2)
    det = float(edge1 @ h)
    if abs(det) < 1e-14:
        return None
    s = origin - a
    u = float(s @ h) / det
    q = np.cross(s, edge1)
    v = float(direction @ q) / det
    t = float(edge2 @ q) / det
    if u >= -1e-10 and v >= -1e-10 and u + v <= 1 + 1e-10 and t >= 0:
        return t
    return None


def _triangles_intersect(a, b):
    """Triangle SAT, including coplanar edge crossings and touching boundaries."""
    a, b = np.asarray(a), np.asarray(b)
    ea, eb = np.roll(a, -1, axis=0) - a, np.roll(b, -1, axis=0) - b
    na, nb = np.cross(ea[0], ea[1]), np.cross(eb[0], eb[1])
    axes = [na, nb]
    axes.extend(np.cross(x, y) for x in ea for y in eb)
    # In-plane separating axes are essential for coplanar triangles.
    axes.extend(np.cross(na, x) for x in ea)
    axes.extend(np.cross(nb, x) for x in eb)
    for axis in axes:
        size = np.linalg.norm(axis)
        if size < 1e-14:
            continue
        axis = axis / size
        pa, pb = a @ axis, b @ axis
        if pa.max() < pb.min() - 1e-10 or pb.max() < pa.min() - 1e-10:
            return False
    return True


class _Surface:
    """World triangles with a Blender BVH, or a small offline geometry oracle."""
    def __init__(self, vertices, triangles, polygon_ids=None, tree=None):
        self.vertices = np.asarray(vertices, dtype=float)
        self.triangles = np.asarray(triangles, dtype=int)
        if (self.vertices.ndim != 2 or self.vertices.shape[1] != 3
                or not np.isfinite(self.vertices).all() or not len(self.vertices)
                or self.triangles.ndim != 2 or self.triangles.shape[1] != 3
                or not len(self.triangles) or self.triangles.min() < 0
                or self.triangles.max() >= len(self.vertices)):
            raise ValueError("mesh must have finite vertices and non-empty valid triangles")
        self.faces = self.vertices[self.triangles]
        if np.any(np.linalg.norm(np.cross(self.faces[:, 1] - self.faces[:, 0],
                                         self.faces[:, 2] - self.faces[:, 0]), axis=1) < 1e-14):
            raise ValueError("mesh contains degenerate triangles")
        self.polygon_ids = list(range(len(self.triangles))) if polygon_ids is None else list(polygon_ids)
        self.tree = tree
        edges = {}
        for face in self.triangles:
            for a, b in zip(face, np.roll(face, -1)):
                edge = tuple(sorted((int(a), int(b))))
                edges[edge] = edges.get(edge, 0) + 1
        self.closed = all(count == 2 for count in edges.values())
        self.epsilon = max(1e-10, float(np.linalg.norm(np.ptp(self.vertices, axis=0))) * 1e-9)

    def nearest(self, point):
        if self.tree is not None:
            from mathutils import Vector
            location, normal, index, distance = self.tree.find_nearest(Vector(point))
            if location is None:
                raise ValueError("BVH has no nearest surface")
            return np.array(location), np.array(normal), float(distance)
        choices = [_closest_triangle(point, face) for face in self.faces]
        index = min(range(len(choices)), key=lambda i: np.linalg.norm(choices[i] - point))
        face = self.faces[index]
        normal = np.cross(face[1] - face[0], face[2] - face[0])
        normal /= np.linalg.norm(normal)
        return choices[index], normal, float(np.linalg.norm(choices[index] - point))

    def ray(self, origin, direction, limit=float("inf")):
        if self.tree is not None:
            from mathutils import Vector
            hit = self.tree.ray_cast(Vector(origin), Vector(direction), limit)
            return None if hit[0] is None else float(hit[3])
        hits = [_ray_triangle(origin, direction, face) for face in self.faces]
        return min((t for t in hits if t is not None and t <= limit), default=None)

    def signed(self, point):
        nearest, normal, distance = self.nearest(point)
        if distance <= self.epsilon:
            return 0.0
        if not self.closed:
            return -distance if float((point - nearest) @ normal) < 0 else distance
        # Odd/even crossings, independent of winding and reflected transforms.
        direction = np.array((1.0, .371390676, .529137111))
        direction /= np.linalg.norm(direction)
        if self.tree is None:
            hits = sorted(t for face in self.faces
                          if (t := _ray_triangle(point, direction, face)) is not None)
            unique = []
            for t in hits:
                if not unique or t - unique[-1] > self.epsilon:
                    unique.append(t)
            inside = len(unique) % 2 == 1
        else:
            origin, crossings = np.array(point, dtype=float), 0
            # Every crossing advances beyond duplicate coplanar triangle hits.
            for _ in range(len(self.triangles) + 1):
                t = self.ray(origin, direction)
                if t is None:
                    break
                crossings += 1
                origin += direction * (t + self.epsilon * 4)
            else:
                raise RuntimeError("BVH parity traversal failed to terminate")
            inside = crossings % 2 == 1
        return -distance if inside else distance

    def overlaps(self, other):
        if self.tree is not None and other.tree is not None:
            pairs = self.tree.overlap(other.tree)
        else:
            pairs = []
            for i, a in enumerate(self.faces):
                for j, b in enumerate(other.faces):
                    if np.any(a.max(axis=0) < b.min(axis=0) - 1e-10) or np.any(b.max(axis=0) < a.min(axis=0) - 1e-10):
                        continue
                    if _triangles_intersect(a, b):
                        pairs.append((i, j))
        return {(self.polygon_ids[i], other.polygon_ids[j]) for i, j in pairs}


def _world_surface(obj, *, evaluated, depsgraph=None):
    from mathutils.bvhtree import BVHTree
    from mathutils import Vector

    _mesh_object(obj)
    owner = obj.evaluated_get(depsgraph) if evaluated else obj
    mesh = owner.to_mesh() if evaluated else owner.data
    try:
        mesh.calc_loop_triangles()
        vertices = [tuple(owner.matrix_world @ vertex.co) for vertex in mesh.vertices]
        triangles = [tuple(triangle.vertices) for triangle in mesh.loop_triangles]
        ids = [triangle.polygon_index for triangle in mesh.loop_triangles]
        tree = BVHTree.FromPolygons([Vector(point) for point in vertices], triangles,
                                   all_triangles=True, epsilon=0.0)
        return _Surface(vertices, triangles, ids, tree)
    finally:
        if evaluated:
            owner.to_mesh_clear()


def _occluded_indices(points, normals, garment, offset_m):
    result = []
    for index, (point, normal) in enumerate(zip(points, normals)):
        point, normal = np.asarray(point, dtype=float), np.asarray(normal, dtype=float)
        length = np.linalg.norm(normal)
        if length <= 1e-14:
            continue
        normal = normal / length
        # Start just behind the skin: tolerance permits a slightly embedded
        # covering surface, but proximity at an uncovered silhouette is not a hit.
        origin = point - normal * offset_m
        hit = garment.ray(origin, normal)
        if hit is not None:
            result.append(index)
    return result


def build_occluded_vertex_group(body_obj, garment_obj, *, name="Occluded", offset_m=0.002):
    """Build a body group using outward-normal rays against evaluated clothing.

    契约必需键: body, garment, groupName, vertexCount, warnings.
    诊断扩展键: vertexRatio, totalVertices, method. Body base vertices are used
    so indices remain valid for MASK; garment uses evaluated world geometry.
    offset_m (metres) allows clothing this far behind the skin. An outward ray
    must actually hit clothing; nearby uncovered vertices are never masked by
    distance alone. Large/unrelated objects should be excluded by the caller.
    """
    _mesh_object(body_obj)
    _mesh_object(garment_obj)
    offset_m = _nonnegative(offset_m, "offset_m")
    if body_obj is garment_obj:
        raise ValueError("body and garment must be different objects")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be non-empty")
    import bpy

    surface = _world_surface(garment_obj, evaluated=True,
                             depsgraph=bpy.context.evaluated_depsgraph_get())
    normal_matrix = body_obj.matrix_world.to_3x3().inverted().transposed()
    points = [tuple(body_obj.matrix_world @ v.co) for v in body_obj.data.vertices]
    normals = [tuple(normal_matrix @ v.normal) for v in body_obj.data.vertices]
    indices = _occluded_indices(points, normals, surface, offset_m)
    group = body_obj.vertex_groups.get(name) or body_obj.vertex_groups.new(name=name)
    if points:
        group.remove(list(range(len(points))))
    if indices:
        group.add(indices, 1.0, "REPLACE")
    return {"body": body_obj, "garment": garment_obj, "groupName": group.name,
            "vertexCount": len(indices), "vertexRatio": len(indices) / len(points) if points else 0.0,
            "totalVertices": len(points), "method": "evaluated-garment-outward-ray",
            "warnings": ["Occlusion uses base body vertices; build before topology-changing body modifiers"]}


def apply_mask_modifier(body_obj, group_name="Occluded", *, invert=True):
    """Attach MASK; invert=True hides the selected body vertices.

    契约必需键: object, modifier, groupName, invert, warnings.
    诊断扩展键: modifierName, affectedVertices (vertices hidden by the mask).
    """
    _mesh_object(body_obj)
    if not isinstance(invert, bool):
        raise ValueError("invert must be bool")
    group = body_obj.vertex_groups.get(group_name)
    if group is None:
        raise ValueError("vertex group does not exist: " + str(group_name))
    selected = sum(any(g.group == group.index and g.weight > 0 for g in v.groups)
                   for v in body_obj.data.vertices)
    modifier = body_obj.modifiers.new(name="DSH Occluded Skin", type="MASK")
    modifier.vertex_group = group.name
    modifier.invert_vertex_group = invert
    return {"object": body_obj, "modifier": modifier, "groupName": group.name,
            "invert": invert, "modifierName": modifier.name,
            "affectedVertices": selected if invert else len(body_obj.data.vertices) - selected,
            "warnings": []}


def transfer_weights_corrective_smooth(garment_obj, body_obj, *, transfer_data_type="VGROUP_WEIGHTS", smooth_factor=0.5, smooth_repeat=3):
    """Configure live nearest-surface weight transfer and corrective smoothing.

    契约必需键: object, body, transferModifier, smoothModifier, warnings.
    诊断扩展键: transferredVertexGroups (configured groups; transfer evaluates
    lazily), smoothSettings. REST_STATE uses the original garment as rest_source
    ORCO, Blender's unbound rest-state mode; no context-dependent bind op.
    """
    _mesh_object(garment_obj)
    _mesh_object(body_obj)
    if garment_obj is body_obj:
        raise ValueError("body and garment must be different objects")
    if transfer_data_type != "VGROUP_WEIGHTS":
        raise ValueError("transfer_data_type must be VGROUP_WEIGHTS")
    smooth_factor = _nonnegative(smooth_factor, "smooth_factor")
    if smooth_factor > 1:
        raise ValueError("smooth_factor must be between 0 and 1")
    if isinstance(smooth_repeat, bool) or not isinstance(smooth_repeat, int) or not 0 <= smooth_repeat <= 10000:
        raise ValueError("smooth_repeat must be an integer between 0 and 10000")
    for source in body_obj.vertex_groups:
        if garment_obj.vertex_groups.get(source.name) is None:
            garment_obj.vertex_groups.new(name=source.name)
    transfer = garment_obj.modifiers.new(name="DSH Weight Transfer", type="DATA_TRANSFER")
    smooth = None
    try:
        transfer.object = body_obj
        transfer.use_vert_data = True
        transfer.data_types_verts = {transfer_data_type}
        transfer.vert_mapping = "POLYINTERP_NEAREST"
        transfer.layers_vgroup_select_src = "ALL"
        transfer.layers_vgroup_select_dst = "NAME"
        transfer.mix_mode = "REPLACE"
        transfer.mix_factor = 1.0
        smooth = garment_obj.modifiers.new(name="DSH Corrective Smooth", type="CORRECTIVE_SMOOTH")
        smooth.factor = smooth_factor
        smooth.iterations = smooth_repeat
        smooth.rest_source = "ORCO"
        smooth.smooth_type = "LENGTH_WEIGHTED"
        smooth.use_pin_boundary = True
    except Exception:
        if smooth is not None:
            garment_obj.modifiers.remove(smooth)
        garment_obj.modifiers.remove(transfer)
        raise
    return {"object": garment_obj, "body": body_obj, "transferModifier": transfer,
            "smoothModifier": smooth, "transferredVertexGroups": len(body_obj.vertex_groups),
            "smoothSettings": {"factor": smooth_factor, "repeat": smooth_repeat,
                               "restState": "REST_STATE", "restSource": "ORCO"},
            "warnings": ["Weight transfer is live; evaluate modifiers to materialize weights"]}


def _segment_distance(a, b, c, d):
    """Shortest distance between closed segments, including parallel cases."""
    u, v, w = b - a, d - c, a - c
    aa, bb, cc = float(u @ u), float(u @ v), float(v @ v)
    dd, ee = float(u @ w), float(v @ w)
    determinant = aa * cc - bb * bb
    s = float(np.clip((bb * ee - cc * dd) / determinant, 0, 1)) if determinant > 1e-28 else 0.0
    t = (bb * s + ee) / cc
    if t < 0:
        t, s = 0.0, float(np.clip(-dd / aa, 0, 1))
    elif t > 1:
        t, s = 1.0, float(np.clip((bb - dd) / aa, 0, 1))
    return float(np.linalg.norm(w + s * u - t * v))


def _triangle_gap(a, b):
    """Exact unsigned separation for disjoint triangles, including skew edges."""
    distances = [np.linalg.norm(p - _closest_triangle(p, target))
                 for source, target in ((a, b), (b, a)) for p in source]
    distances.extend(_segment_distance(x, y, z, w)
                     for x, y in zip(a, np.roll(a, -1, axis=0))
                     for z, w in zip(b, np.roll(b, -1, axis=0)))
    return float(min(distances))


def _surface_gap(a, b):
    """Continuous unsigned gap; BVH nearest-range supplies conservative candidates."""
    best = min(a.nearest(point)[2] for point in b.vertices)
    best = min(best, min(b.nearest(point)[2] for point in a.vertices))
    for face in a.faces:
        if best <= max(a.epsilon, b.epsilon):
            break
        center = face.mean(axis=0)
        radius = max(np.linalg.norm(point - center) for point in face)
        if b.tree is not None:
            from mathutils import Vector
            candidates = {hit[2] for hit in b.tree.find_nearest_range(
                Vector(center), float(radius + best + b.epsilon))}
        else:
            candidates = range(len(b.faces))
        for index in candidates:
            other = b.faces[index]
            axes_gap = np.maximum(0, np.maximum(face.min(axis=0) - other.max(axis=0),
                                                other.min(axis=0) - face.max(axis=0)))
            if np.linalg.norm(axes_gap) >= best:
                continue
            best = min(best, _triangle_gap(face, other))
    return best


def _measure_surfaces(a, b, tolerance_mm):
    signed = [a.signed(point) * 1000 for point in b.vertices]
    # B is clothing/query; A is body/reference. Reversing them changes inside.
    pairs = len(a.overlaps(b))
    minimum = min(signed)
    if minimum >= 0:
        minimum = 0.0 if pairs else _surface_gap(a, b) * 1000
    negative = sum(distance < -a.epsilon * 1000 for distance in signed)
    return {"intersectingPairs": pairs, "minSignedDistanceMm": minimum,
            "negativeVertices": negative, "deepPenetratingVertices": sum(d < -2.0 for d in signed),
            "passed": pairs == 0 and minimum >= -tolerance_mm}


def bvh_between_meshes(mesh_a, mesh_b, *, frames=None, tolerance_mm=0.0, use_evaluated=True):
    """Measure evaluated WORLD-space polygon intersections and signed vertex gap.

    契约必需键: meshA, meshB, frames, intersectingPairs, minSignedDistanceMm,
    toleranceMm, passed, warnings. Per-frame required: frame, intersectingPairs,
    minSignedDistanceMm, passed. 诊断扩展键 (also per frame): negativeVertices,
    deepPenetratingVertices, use_evaluated; top-level distanceMethod/signMethod.
    Polygon pairs are deduplicated after triangulation, with BVH epsilon=0;
    toleranceMm never inflates intersection counts. B vertices are tested against
    A: closed A uses winding-independent parity, open A uses oriented nearest
    normals (a local signed gap, not a solid-inside proof). Negative penetration
    depths sample B vertices; non-negative clearance is the continuous triangle
    gap including skew edge pairs, using conservative BVH nearest-range bounds.
    Intersections force clearance <=0. This is not a continuous maximum-depth
    or self-collision test.

    frames=None samples current frame. Counts aggregate by maximum, signed gap
    by minimum, passed by all; scene frame AND subframe are restored on errors.
    A frame passes iff pairs==0 and gap>=-tolerance_mm. use_evaluated is strict:
    failed evaluation raises rather than falling back to original geometry.

    Fitted garments: compare UNMASKED body skin after MASK vs garment, pairs=0.
    A single watertight shell may permit bending depth <=2.0 mm. Free capes:
    body/cape pairs=0 AND separate self deep penetration (>2.0 mm) count=0;
    micron-scale crease contact alone is not a deep-self-penetration failure.
    This two-object primitive does not certify self collision. World units are
    metres (scene.unit_settings.scale_length is not applied).
    """
    _mesh_object(mesh_a)
    _mesh_object(mesh_b)
    if mesh_a is mesh_b:
        raise ValueError("requires two different meshes; self collision is a separate check")
    tolerance_mm = _nonnegative(tolerance_mm, "tolerance_mm")
    if not isinstance(use_evaluated, bool):
        raise ValueError("use_evaluated must be bool")
    if frames is not None:
        frames = list(frames)
        if not frames or len(frames) > 250 or any(isinstance(f, bool) or not isinstance(f, int) for f in frames):
            raise ValueError("frames must contain 1..250 integer frames")
    import bpy

    scene = bpy.context.scene
    original, subframe = scene.frame_current, getattr(scene, "frame_subframe", 0.0)
    samples, warnings = [], []
    try:
        for frame in frames if frames is not None else [original]:
            if frames is not None:
                scene.frame_set(frame)
            bpy.context.view_layer.update()
            graph = bpy.context.evaluated_depsgraph_get() if use_evaluated else None
            a = _world_surface(mesh_a, evaluated=use_evaluated, depsgraph=graph)
            b = _world_surface(mesh_b, evaluated=use_evaluated, depsgraph=graph)
            if not a.closed:
                warnings.append("meshA is open: signed gap uses oriented nearest normals; inside is not a solid proof")
            sample = _measure_surfaces(a, b, tolerance_mm)
            sample.update(frame=frame, use_evaluated=use_evaluated)
            samples.append(sample)
    finally:
        if frames is not None:
            scene.frame_set(original, subframe=subframe)
            bpy.context.view_layer.update()
    return {"meshA": mesh_a.name, "meshB": mesh_b.name, "frames": samples,
            "intersectingPairs": max(s["intersectingPairs"] for s in samples),
            "minSignedDistanceMm": min(s["minSignedDistanceMm"] for s in samples),
            "negativeVertices": max(s["negativeVertices"] for s in samples),
            "deepPenetratingVertices": max(s["deepPenetratingVertices"] for s in samples),
            "toleranceMm": tolerance_mm, "use_evaluated": use_evaluated,
            "passed": all(s["passed"] for s in samples), "warnings": sorted(set(warnings)),
            "distanceMethod": "continuous-triangle-gap+meshB-vertex-penetration",
            "signMethod": "closed-parity-or-open-oriented-normal"}
