"""External mesh continuation with offline-testable geometry and lazy Blender imports.

Distances are metres (independent of scene display units). Required result keys
from the original contracts are preserved; diagnostic extension keys are described
on each operator. Objects and images in results are live Blender datablocks.
Projection baking uses orthographic, aspect-preserving reference framing, not
inferred camera intrinsics. It writes UV texels directly, with BVH visibility.
"""

from contextlib import contextmanager
from math import isfinite, radians

import numpy as np

from ._context import apply_modifier, object_context, objects_list

__all__ = [
    "normalize_external_mesh", "remesh_decimate", "smart_uv_rebuild",
    "bake_maps", "project_views_bake",
]


def _number(value, name, minimum=0.0, *, inclusive=False):
    if isinstance(value, (bool, np.bool_)):
        raise ValueError(name + " must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(name + " must be a finite number") from exc
    if not isfinite(result) or result < minimum or (not inclusive and result == minimum):
        raise ValueError(name + " is outside its permitted range")
    return result


def _integer(value, name, minimum=1, maximum=None):
    result = _number(value, name, minimum, inclusive=True)
    if result != int(result) or (maximum is not None and result > maximum):
        raise ValueError(name + " must be an integer in its permitted range")
    return int(result)


def _points(points, dimensions=3):
    try:
        result = np.asarray(points, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise ValueError("Expected finite coordinate vectors") from exc
    if result.ndim != 2 or result.shape[1] != dimensions or not len(result) or not np.isfinite(result).all():
        raise ValueError("Expected nonempty finite Nx" + str(dimensions) + " coordinates")
    return result


def _bbox(points):
    points = _points(points)
    low, high = points.min(axis=0), points.max(axis=0)
    return {"min": low.tolist(), "max": high.tolist(), "size": (high - low).tolist(),
            "center": ((low + high) * 0.5).tolist()}


def _axis_vector(axis):
    if not isinstance(axis, str) or axis.upper() not in {"X", "Y", "Z", "+X", "+Y", "+Z", "-X", "-Y", "-Z"}:
        raise ValueError("Axis must be X, Y, Z or a signed equivalent")
    axis = axis.upper()
    vector = np.zeros(3)
    vector["XYZ".index(axis[-1])] = -1.0 if axis.startswith("-") else 1.0
    return vector


def _resolved_axes(up_axis, forward_axis):
    up, forward = _axis_vector(up_axis), _axis_vector(forward_axis)
    warnings = []
    if abs(float(up @ forward)) > 0.5:
        # The frozen Y/-Y defaults are degenerate. Explicit source -Z is the
        # approved fallback; it cannot define a frame with a Z source up axis.
        if abs(up[2]) > 0.5:
            raise ValueError("up_axis and forward_axis must be non-collinear: received up_axis=" + repr(up_axis) +
                             ", forward_axis=" + repr(forward_axis) + "; -Z fallback is also collinear; provide a nonparallel forward_axis")
        forward_axis = "-Z"
        warnings.append("forward_axis and up_axis are collinear (frozen default values are degenerate); falling back to source -Z forward")
    return up_axis.upper().lstrip("+"), forward_axis.upper().lstrip("+"), warnings


def _source_rotation(up_axis, forward_axis):
    up_axis, forward_axis, warnings = _resolved_axes(up_axis, forward_axis)
    up, forward = _axis_vector(up_axis), _axis_vector(forward_axis)
    source = np.column_stack((np.cross(up, forward), forward, up))
    destination = np.column_stack(((1., 0., 0.), (0., -1., 0.), (0., 0., 1.)))
    return destination @ source.T, warnings


def _normalization_plan(points, target_height_m=None, up_axis="Y", forward_axis="-Y"):
    points = _points(points)
    rotation, warnings = _source_rotation(up_axis, forward_axis)
    rotated = points @ rotation.T
    bounds = _bbox(rotated)
    height = bounds["size"][2]
    if height <= 1e-12:
        raise ValueError("Source mesh has zero height along up_axis")
    scale = 1.0 if target_height_m is None else _number(target_height_m, "target_height_m") / height
    transform = np.eye(4)
    transform[:3, :3] = rotation * scale
    transform[2, 3] = -bounds["min"][2] * scale
    return transform, scale, warnings


def _next_decimation_ratio(ratio, observed_faces, target_faces, lower=0.0, upper=1.0):
    ratio = _number(ratio, "ratio")
    observed = _integer(observed_faces, "observed_faces", 0)
    target = _integer(target_faces, "target_faces")
    if not 0 <= lower < upper <= 1 or not lower <= ratio <= upper:
        raise ValueError("Invalid decimation search bracket")
    candidate = ratio * target / observed if observed else (ratio + upper) * 0.5
    if not lower + 1e-6 < candidate < upper - 1e-6 or abs(candidate - ratio) < 1e-6:
        candidate = (lower + upper) * 0.5
    return float(min(1.0, max(1e-6, candidate)))


def _raster_triangle(triangle, width, height=None):
    """Pixel-centre rasterization with a half-open edge rule; returns ids, barycentrics."""
    triangle = _points(triangle, 2)
    if len(triangle) != 3:
        raise ValueError("Rasterization requires one triangle")
    width = _integer(width, "width")
    height = width if height is None else _integer(height, "height")
    a, b, c = triangle
    ab, ac = b - a, c - a
    denominator = ab[0] * ac[1] - ab[1] * ac[0]
    if abs(denominator) <= 1e-15:
        return np.empty(0, dtype=np.int64), np.empty((0, 3))
    lo = np.maximum(0, np.ceil(triangle.min(axis=0) * (width, height) - 0.5).astype(int))
    hi = np.minimum((width - 1, height - 1), np.floor(triangle.max(axis=0) * (width, height) - 0.5).astype(int))
    if np.any(hi < lo):
        return np.empty(0, dtype=np.int64), np.empty((0, 3))
    xx, yy = np.meshgrid(np.arange(lo[0], hi[0] + 1), np.arange(lo[1], hi[1] + 1))
    x, y = (xx.ravel() + 0.5) / width, (yy.ravel() + 0.5) / height
    w1 = ((x - a[0]) * ac[1] - (y - a[1]) * ac[0]) / denominator
    w2 = (ab[0] * (y - a[1]) - ab[1] * (x - a[0])) / denominator
    barycentric = np.column_stack((1 - w1 - w2, w1, w2))
    inside = np.all(barycentric >= -1e-12, axis=1)
    for index, (start, end) in enumerate(((b, c), (c, a), (a, b))):
        edge = (end - start) * (1 if denominator > 0 else -1)
        inclusive = edge[1] > 0 or (edge[1] == 0 and edge[0] < 0)
        if not inclusive:
            inside &= np.abs(barycentric[:, index]) > 1e-12
    return (yy.ravel()[inside] * width + xx.ravel()[inside]).astype(np.int64), barycentric[inside]


def _uv_diagnostics(uv_faces, vertex_faces=None, resolution=256, triangles=None):
    """UV islands use shared *mesh* edges, not coincident disconnected UV shells.

    Coverage and significant overlap are pixel-centre estimates at resolution;
    uvArea is exact shoelace area. Same-island folds also count as candidates.
    triangles, when supplied, contains (face_index, three UV vectors) from Blender
    tessellation, avoiding a fan approximation for concave n-gons.
    """
    resolution = _integer(resolution, "resolution", 8, 2048)
    faces = [_points(face, 2) for face in uv_faces]
    if not faces or any(len(face) < 3 for face in faces):
        raise ValueError("UV diagnostics require polygon UVs")
    if vertex_faces is not None and (len(vertex_faces) != len(faces) or
            any(len(v) != len(f) for v, f in zip(vertex_faces, faces))):
        raise ValueError("UV and vertex topology must agree")
    parent = list(range(len(faces)))

    def root(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    edge_owners = {}
    areas = []
    for index, face in enumerate(faces):
        areas.append(abs(float(np.sum(face[:, 0] * np.roll(face[:, 1], -1) -
                                      face[:, 1] * np.roll(face[:, 0], -1)))) * 0.5)
        for corner in range(len(face)):
            nxt = (corner + 1) % len(face)
            ends = [(tuple(np.round(face[k], 8)), vertex_faces[index][k] if vertex_faces is not None else None)
                    for k in (corner, nxt)]
            key = tuple(sorted(ends, key=repr))
            for other in edge_owners.get(key, []):
                parent[root(index)] = root(other)
            edge_owners.setdefault(key, []).append(index)
    roots = [root(i) for i in range(len(faces))]
    if triangles is None:
        triangles = [(i, face[[0, j, j + 1]]) for i, face in enumerate(faces)
                     for j in range(1, len(face) - 1)]
    # Retain all owners at multiply occupied pixels, so three stacked islands
    # report all three pairs rather than only pairs involving the first owner.
    owners = {}
    pairs = {}
    mask = np.zeros(resolution * resolution, dtype=bool)
    for face_index, triangle in triangles:
        ids, _ = _raster_triangle(triangle, resolution)
        for pixel in ids.tolist():
            previous = owners.setdefault(pixel, set())
            for other in previous:
                if other != face_index:
                    pair = tuple(sorted((roots[other], roots[face_index])))
                    pairs.setdefault(pair, set()).add(pixel)
            previous.add(face_index)
        mask[ids] = True
    threshold = max(4, int(resolution * resolution * 0.0001))
    return {"islandCount": len(set(roots)), "uvArea": float(sum(areas)),
            "uvUtilization": float(mask.mean()),
            "overlapCandidates": sum(len(pixels) >= threshold for pixels in pairs.values()),
            "outOfBounds": bool(any(np.any((f < -1e-7) | (f > 1 + 1e-7)) for f in faces))}


def _view_frame(direction):
    direction = _points([direction])[0]
    length = float(np.linalg.norm(direction))
    if length <= 1e-12:
        raise ValueError("View direction must be nonzero")
    toward_camera = direction / length
    world_up = np.array((0., 0., 1.)) if abs(toward_camera[2]) < 0.999 else np.array((0., 1., 0.))
    right = np.cross(world_up, toward_camera)
    right /= np.linalg.norm(right)
    up = np.cross(toward_camera, right)
    return np.column_stack((right, up, toward_camera))


def _projection_setup(bounds_points, direction, aspect=1.0):
    bounds_points = _points(bounds_points)
    aspect = _number(aspect, "aspect")
    frame = _view_frame(direction)
    bounds = bounds_points @ frame
    low, high = bounds.min(axis=0), bounds.max(axis=0)
    extent = np.maximum(high[:2] - low[:2], 1e-9)
    extent = np.array((max(extent[0], extent[1] * aspect), max(extent[1], extent[0] / aspect)))
    return frame, (low[:2] + high[:2]) * .5, extent, float(high[2])


def _project_points(points, bounds_points, direction, aspect=1.0, *, setup=None):
    points = _points(points)
    frame, center, extent, front_plane = setup if setup is not None else _projection_setup(bounds_points, direction, aspect)
    local = points @ frame
    uv = (local[:, :2] - center) / extent + 0.5
    return uv, local[:, 2], front_plane


def _view_coverage(points, normals, bounds_points, direction, aspect=1.0, *, setup=None):
    points, normals = _points(points), _points(normals)
    if points.shape != normals.shape:
        raise ValueError("Point/normal shapes must agree")
    setup = setup if setup is not None else _projection_setup(bounds_points, direction, aspect)
    uv, depth, front_plane = _project_points(points, bounds_points, direction, aspect, setup=setup)
    valid = ((normals @ setup[0][:, 2]) > 1e-6) & np.all((uv >= 0) & (uv <= 1), axis=1)
    return uv, depth, front_plane, valid


def _blend_view_pixels(canvas, covered, pixel_ids, colors, *, mode="FRONT_FIRST", weights=None, weight_sum=None):
    """Apply one already-visible reference sample; return accepted pixel ids."""
    if mode not in {"FRONT_FIRST", "AVERAGE"}:
        raise ValueError("Unsupported blend_mode")
    pixel_ids = np.asarray(pixel_ids, dtype=np.int64)
    colors = np.asarray(colors, dtype=np.float64)
    if colors.shape != (len(pixel_ids), 4) or not np.isfinite(colors).all():
        raise ValueError("Reference samples must be finite RGBA colors")
    valid = colors[:, 3] > 1e-6
    if mode == "FRONT_FIRST":
        valid &= ~covered[pixel_ids]
        accepted = pixel_ids[valid]
        canvas[accepted] = colors[valid]
    else:
        if weights is None or weight_sum is None:
            raise ValueError("AVERAGE requires weights and an accumulation buffer")
        weights = np.asarray(weights, dtype=np.float64) * colors[:, 3]
        accepted = pixel_ids[valid]
        canvas[accepted, :3] += colors[valid, :3] * weights[valid, None]
        weight_sum[accepted] += weights[valid]
        canvas[accepted, 3] = 1
    covered[accepted] = True
    return accepted


def _pixel_stats(pixels):
    pixels = np.asarray(pixels, dtype=np.float64)
    if pixels.ndim == 1 and pixels.size % 4 == 0:
        pixels = pixels.reshape(-1, 4)
    if pixels.ndim != 2 or pixels.shape[1] != 4 or not len(pixels) or not np.isfinite(pixels).all():
        raise ValueError("Expected finite nonempty RGBA pixels")
    rgb = pixels[:, :3]
    return {"min": float(rgb.min()), "max": float(rgb.max()),
            "mean": float(rgb.mean()), "stddev": float(rgb.std())}


def _mesh(obj):
    if getattr(obj, "type", None) != "MESH" or getattr(obj, "mode", "OBJECT") != "OBJECT":
        raise ValueError("An editable mesh object in OBJECT mode is required")
    if not len(obj.data.vertices) or not len(obj.data.polygons):
        raise ValueError("Mesh must contain vertices and polygon faces")
    return obj


def _world_vertices(obj, *, surface_only=False):
    from mathutils import Vector
    used = {index for polygon in obj.data.polygons for index in polygon.vertices} if surface_only else None
    return [tuple(obj.matrix_world @ Vector(vertex.co)) for vertex in obj.data.vertices
            if used is None or vertex.index in used]


def _topology_counts(bm):
    unseen = set(bm.verts)
    parts = 0
    while unseen:
        parts += 1
        stack = [unseen.pop()]
        while stack:
            vertex = stack.pop()
            for edge in vertex.link_edges:
                other = edge.other_vert(vertex)
                if other in unseen:
                    unseen.remove(other)
                    stack.append(other)
    return sum(not edge.is_manifold for edge in bm.edges), parts


def normalize_external_mesh(objs, *, target_height_m=None, up_axis="Y", forward_axis="-Y", recalc_normals=True, merge_doubles=1e-5, drop_loose=True):
    """Normalize source axes to Z-up/-Y-forward; preserve parts under an Empty.

    Required keys: objects (input Object list), bboxWorld (min/max/size/center
    world-space triples), heightM (Z extent), upAxis ('Z'), warnings (strings).
    Diagnostic extensions: scaleApplied, mergedVertices, droppedLoose (number of
    removed loose vertices plus edges), partCount (mesh-object count), parentName,
    nonManifoldEdges (including boundaries), looseParts (disconnected components),
    resolvedUpAxis and resolvedForwardAxis (actual source axes used), axisSource
    ('explicit' or 'fallback_-Z').
    merge_doubles is in metres after normalization. Collinear source defaults
    fall back to source -Z forward with an explicit warning. If source up is
    also Z, callers must supply a nonparallel forward axis. Valid axis pairs map
    to output +Z up / -Y forward using a right-handed orthogonal transform.
    Mesh data is made single-user before cleanup. Existing input-parent links are
    retained; outside parents are detached with world matrices preserved.
    """
    objects = objects_list(objs)
    if not objects or len({id(obj) for obj in objects}) != len(objects):
        raise ValueError("Provide nonempty distinct objects")
    if any(getattr(obj, "type", None) not in {"MESH", "EMPTY"} for obj in objects):
        raise ValueError("Normalization accepts mesh objects and hierarchy empties")
    meshes = [_mesh(obj) for obj in objects if obj.type == "MESH"]
    if not meshes:
        raise ValueError("At least one mesh object is required")
    merge_doubles = _number(merge_doubles, "merge_doubles", inclusive=True)
    if type(recalc_normals) is not bool or type(drop_loose) is not bool:
        raise ValueError("recalc_normals and drop_loose must be boolean")
    resolved_up, resolved_forward, _ = _resolved_axes(up_axis, forward_axis)
    if target_height_m is not None:
        target_height_m = _number(target_height_m, "target_height_m")
    transform, scale, warnings = _normalization_plan(
        [p for obj in meshes for p in _world_vertices(obj, surface_only=drop_loose)], target_height_m, up_axis, forward_axis)
    import bpy
    import bmesh
    from mathutils import Matrix

    parent = bpy.data.objects.new("DSH External Mesh", None)
    bpy.context.collection.objects.link(parent)
    object_set = set(objects)
    roots = [obj for obj in objects if obj.parent not in object_set]
    for obj in roots:
        world = obj.matrix_world.copy()
        if obj.parent is not None:
            warnings.append(obj.name + ": detached parent outside input selection")
        obj.parent = parent
        obj.matrix_world = world
    parent.matrix_world = Matrix(transform.tolist())
    bpy.context.view_layer.update()
    merged, dropped, nonmanifold, components = 0, 0, 0, 0
    for obj in meshes:
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        bm = bmesh.new()
        try:
            bm.from_mesh(obj.data)
            world = obj.matrix_world.copy()
            inverse = world.inverted()
            # A metre tolerance must not depend on object nonuniform scale.
            bmesh.ops.transform(bm, matrix=world, verts=list(bm.verts))
            before = len(bm.verts)
            if merge_doubles:
                bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=merge_doubles)
            merged += before - len(bm.verts)
            if drop_loose:
                before_loose = len(bm.verts) + len(bm.edges)
                loose_edges = [edge for edge in bm.edges if not edge.link_faces]
                if loose_edges:
                    bmesh.ops.delete(bm, geom=loose_edges, context="EDGES")
                loose_vertices = [vertex for vertex in bm.verts if not vertex.link_faces]
                if loose_vertices:
                    bmesh.ops.delete(bm, geom=loose_vertices, context="VERTS")
                dropped += before_loose - len(bm.verts) - len(bm.edges)
            if recalc_normals:
                # bmesh equivalent of recalc_normals_outside (removed as an
                # edit-mode operator in recent Blender versions).
                bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
            bad_edges, parts = _topology_counts(bm)
            nonmanifold += bad_edges
            components += parts
            if bad_edges:
                warnings.append(obj.name + ": " + str(bad_edges) + " non-manifold/boundary edges")
            if parts > 1:
                warnings.append(obj.name + ": " + str(parts) + " disconnected components")
            bmesh.ops.transform(bm, matrix=inverse, verts=list(bm.verts))
            bm.to_mesh(obj.data)
            obj.data.update()
        finally:
            bm.free()
    bpy.context.view_layer.update()
    bounds = _bbox([p for obj in meshes for p in _world_vertices(obj)])
    # Loose geometry removal/welding may change the lowest point. Correct using
    # the actual surviving vertices, not object bounding-box corner estimates.
    if bounds["size"][2] <= 1e-12:
        raise ValueError("Cleanup left no nonzero-height mesh surface")
    parent.location.z -= bounds["min"][2]
    if target_height_m is not None:
        correction = target_height_m / bounds["size"][2]
        parent.matrix_world = Matrix.Diagonal((correction, correction, correction, 1.)) @ parent.matrix_world
        scale *= correction
    bpy.context.view_layer.update()
    bounds = _bbox([p for obj in meshes for p in _world_vertices(obj)])
    return {"objects": objects, "bboxWorld": bounds, "heightM": bounds["size"][2],
            "upAxis": "Z", "warnings": warnings, "scaleApplied": scale,
            "mergedVertices": merged, "droppedLoose": dropped,
            "partCount": len(meshes), "parentName": parent.name,
            "nonManifoldEdges": nonmanifold, "looseParts": components,
            "resolvedUpAxis": resolved_up, "resolvedForwardAxis": resolved_forward,
            "axisSource": "fallback_-Z" if abs(float(_axis_vector(up_axis) @ _axis_vector(forward_axis))) > .5 else "explicit"}


def remesh_decimate(obj, *, target_faces=None, voxel_size=None, method="DECIMATE", preserve_uv=False):
    """Reduce polygons with bounded Decimate search, optionally after voxel remesh.

    Required keys: object, method, beforeFaces, afterFaces, warnings.
    Diagnostic extensions: reductionRatio (1-after/before), targetFaces,
    voxelSize (metres), uvPreserved. voxel_size selects VOXEL regardless of the
    default method. A target adds post-remesh decimation. Search uses at most 12
    evaluations and stops after three identical counts; closest result wins.
    Voxel topology cannot preserve UVs: they are rebuilt when requested and a
    warning reports the loss; uvPreserved remains false. Non-voxel Decimate
    retains UV custom data and delimiters when preserve_uv is true.
    """
    _mesh(obj)
    if not isinstance(method, str) or method.upper() not in {"DECIMATE", "VOXEL", "REMESH"}:
        raise ValueError("method must be DECIMATE, VOXEL or REMESH")
    method = method.upper()
    target_faces = None if target_faces is None else _integer(target_faces, "target_faces")
    voxel_size = None if voxel_size is None else _number(voxel_size, "voxel_size")
    if type(preserve_uv) is not bool:
        raise ValueError("preserve_uv must be boolean")
    if voxel_size is None and (method != "DECIMATE" or target_faces is None):
        raise ValueError("Provide target_faces for DECIMATE or voxel_size for voxel remeshing")
    import bpy
    from mathutils import Matrix

    warnings = []
    before = len(obj.data.polygons)
    had_uv = bool(len(obj.data.uv_layers))
    if obj.data.users > 1:
        obj.data = obj.data.copy()
    actual_method = "VOXEL" if voxel_size is not None else "DECIMATE"
    if voxel_size is not None:
        # Remesh evaluates in object units: temporarily work in world metres,
        # then restore the original transform/hierarchy and local coordinates.
        world = obj.matrix_world.copy()
        inverse = world.inverted()
        obj.data.transform(world)
        obj.matrix_world = Matrix.Identity(4)
        modifier = None
        try:
            modifier = obj.modifiers.new("DSH Voxel Remesh", "REMESH")
            modifier.mode = "VOXEL"
            modifier.voxel_size = voxel_size
            modifier.use_smooth_shade = True
            apply_modifier(obj, modifier)
            modifier = None
        finally:
            if modifier is not None:
                obj.modifiers.remove(modifier)
            obj.data.transform(inverse)
            obj.matrix_world = world
            bpy.context.view_layer.update()
        if had_uv:
            warnings.append("Voxel remeshing replaces topology and cannot preserve original UVs")
    if target_faces is not None and len(obj.data.polygons) > target_faces:
        modifier = obj.modifiers.new("DSH Budget Decimate", "DECIMATE")
        modifier.decimate_type = "COLLAPSE"
        if preserve_uv:
            modifier.delimit = {"UV", "SEAM"}
        ratio = min(1., target_faces / len(obj.data.polygons))
        lower, upper, best, history = 0., 1., None, []
        try:
            for _ in range(12):
                modifier.ratio = ratio
                bpy.context.view_layer.update()
                evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
                observed = len(evaluated.data.polygons)
                score = (abs(observed - target_faces), observed > target_faces)
                if best is None or score < best[0]:
                    best = (score, ratio, observed)
                history.append(observed)
                if abs(observed - target_faces) <= max(1, target_faces * .02):
                    break
                if len(history) >= 3 and len(set(history[-3:])) == 1:
                    warnings.append("Face budget search plateaued after three equal measurements")
                    break
                if observed > target_faces:
                    upper = ratio
                else:
                    lower = ratio
                if upper - lower < 1e-6:
                    break
                ratio = _next_decimation_ratio(ratio, observed, target_faces, lower, upper)
            modifier.ratio = best[1]
            apply_modifier(obj, modifier)
            modifier = None
        finally:
            # Applied modifiers are removed by Blender; never dereference an
            # invalid RNA object after a successful apply.
            if modifier is not None:
                obj.modifiers.remove(modifier)
    if not preserve_uv:
        for layer in list(obj.data.uv_layers):
            obj.data.uv_layers.remove(layer)
    elif voxel_size is not None and had_uv:
        smart_uv_rebuild(obj)
        warnings.append("Generated replacement UVs; original UV correspondence was lost")
    after = len(obj.data.polygons)
    if target_faces is not None and abs(after - target_faces) > max(1, target_faces * .05):
        warnings.append("Closest attainable polygon count differs from target by more than 5%")
    return {"object": obj, "method": actual_method, "beforeFaces": before,
            "afterFaces": after, "warnings": warnings,
            "reductionRatio": 1. - after / before, "targetFaces": target_faces,
            "voxelSize": voxel_size,
            "uvPreserved": bool(preserve_uv and had_uv and voxel_size is None and len(obj.data.uv_layers))}


def _mesh_uv_diagnostics(obj):
    mesh = obj.data
    layer = mesh.uv_layers.active
    faces = [[tuple(layer.data[i].uv) for i in polygon.loop_indices] for polygon in mesh.polygons]
    vertices = [list(polygon.vertices) for polygon in mesh.polygons]
    mesh.calc_loop_triangles()
    triangles = [(tri.polygon_index, [tuple(layer.data[i].uv) for i in tri.loops]) for tri in mesh.loop_triangles]
    return _uv_diagnostics(faces, vertices, triangles=triangles)


def smart_uv_rebuild(obj, *, angle_limit=66.0, island_margin=0.02, uv_name="UVMap"):
    """Smart-project and pack the named UV layer into 0..1.

    Required keys: object, uvLayer (actual name), islandCount, warnings.
    Diagnostic extensions: uvArea (summed exact polygon area), uvUtilization
    (union coverage in 0..1), overlapCandidates (significant island-pair count;
    includes same-island folds). Union/overlap use a 256-square raster estimate.
    """
    _mesh(obj)
    angle_limit = _number(angle_limit, "angle_limit", inclusive=True)
    island_margin = _number(island_margin, "island_margin", inclusive=True)
    if angle_limit > 89 or island_margin > 1 or not isinstance(uv_name, str) or not uv_name.strip():
        raise ValueError("angle_limit must be [0,89], island_margin [0,1], uv_name nonempty")
    from .uv import ensure_uv_layer, smart_uv_project, pack_islands

    layer = ensure_uv_layer(obj, uv_name)
    smart_uv_project([obj], angle_limit=angle_limit, island_margin=island_margin)
    pack_islands([obj], island_margin=island_margin)
    stats = _mesh_uv_diagnostics(obj)
    warnings = []
    if stats["overlapCandidates"]:
        warnings.append("Significant UV overlap detected at 256-square diagnostic resolution")
    if stats["outOfBounds"]:
        warnings.append("UV coordinates extend outside 0..1")
    return {"object": obj, "uvLayer": layer.name, "islandCount": stats["islandCount"],
            "warnings": warnings, "uvArea": stats["uvArea"],
            "uvUtilization": stats["uvUtilization"], "overlapCandidates": stats["overlapCandidates"]}


def _bake_options(channels, size, samples, margin_px):
    if isinstance(channels, str):
        channels = [channels]
    try:
        channels = [str(channel).upper() for channel in channels]
    except TypeError as exc:
        raise ValueError("channels must be a sequence") from exc
    if not channels or len(set(channels)) != len(channels) or set(channels) - {"BASE_COLOR", "NORMAL", "ROUGHNESS", "AO"}:
        raise ValueError("Unsupported or duplicate bake channels")
    return channels, _integer(size, "size", 16, 8192), _integer(samples, "samples", 1, 4096), _integer(margin_px, "margin_px", 0, int(size) // 2)


@contextmanager
def _temporary_bake_materials(objects):
    """Isolate mesh material slots and node graphs; restore even on bake errors."""
    import bpy
    meshes, materials, slots = [], [], []
    try:
        for obj in objects:
            original = obj.data
            temporary = original.copy()
            meshes.append((obj, original, temporary))
            obj.data = temporary
            if not len(obj.material_slots):
                material = bpy.data.materials.new("DSH Bake Target")
                material.use_nodes = True
                materials.append(material)
                temporary.materials.append(material)
            for index, slot in enumerate(obj.material_slots):
                slots.append((obj, index, slot.link, slot.material))
                material = slot.material.copy() if slot.material is not None else bpy.data.materials.new("DSH Bake Material")
                material.use_nodes = True
                materials.append(material)
                slot.material = material
        yield
    finally:
        for obj, index, link, material in reversed(slots):
            if index < len(obj.material_slots):
                obj.material_slots[index].link = link
                obj.material_slots[index].material = material
        for obj, original, temporary in reversed(meshes):
            obj.data = original
            bpy.data.meshes.remove(temporary)
        for material in reversed(materials):
            if material.users == 0:
                bpy.data.materials.remove(material)


def _active_surfaces(tree):
    outputs = [node for node in tree.nodes if node.bl_idname == "ShaderNodeOutputMaterial" and node.is_active_output]
    if not outputs:
        output = tree.nodes.new("ShaderNodeOutputMaterial")
        outputs = [output]
    return [output.inputs["Surface"] for output in outputs]


def _find_principled(surface):
    pending = [link.from_node for link in surface.links]
    visited, found = set(), []
    while pending:
        node = pending.pop()
        if node in visited:
            continue
        visited.add(node)
        if node.bl_idname == "ShaderNodeBsdfPrincipled":
            found.append(node)
        else:
            pending.extend(link.from_node for socket in node.inputs for link in socket.links)
    return found


@contextmanager
def _emission_channel(objects, channel, socket_losses):
    """Bake raw shader inputs through EMIT, including fully metallic materials."""
    records, created = [], []
    try:
        materials = {slot.material for obj in objects for slot in obj.material_slots if slot.material is not None}
        for material in materials:
            tree = material.node_tree
            for surface in _active_surfaces(tree):
                shaders = _find_principled(surface)
                emission = tree.nodes.new("ShaderNodeEmission")
                created.append((tree, emission))
                emission.inputs["Strength"].default_value = 1.
                color = emission.inputs["Color"]
                if channel == "AO":
                    ao = tree.nodes.new("ShaderNodeAmbientOcclusion")
                    created.append((tree, ao))
                    ao.inputs["Distance"].default_value = 1.0
                    ao.only_local = False
                    tree.links.new(ao.outputs["AO"], color)
                else:
                    socket_name = "Base Color" if channel == "BASE_COLOR" else "Roughness"
                    socket = shaders[0].inputs.get(socket_name) if shaders else None
                    if len(shaders) != 1 or socket is None:
                        socket_losses.append({"channel": channel, "material": material.name,
                                              "reason": "No unique directly reachable Principled input; shader mix/group semantics may be lost",
                                              "fallback": "FIRST_PRINCIPLED_OR_MATERIAL_VALUE"})
                    if socket is not None and socket.is_linked:
                        tree.links.new(socket.links[0].from_socket, color)
                    elif socket is not None:
                        value = socket.default_value
                        color.default_value = value if channel == "BASE_COLOR" else (value, value, value, 1.)
                    else:
                        value = material.roughness
                        color.default_value = material.diffuse_color if channel == "BASE_COLOR" else (value, value, value, 1.)
                previous = [(link.from_socket, link.to_socket) for link in surface.links]
                records.append((tree, surface, previous))
                for link in list(surface.links):
                    tree.links.remove(link)
                tree.links.new(emission.outputs["Emission"], surface)
        yield
    finally:
        for tree, surface, links in reversed(records):
            for link in list(surface.links):
                tree.links.remove(link)
            for source, target in links:
                tree.links.new(source, target)
        for tree, node in reversed(created):
            tree.nodes.remove(node)


def _image_pixels(image):
    values = np.empty(len(image.pixels), dtype=np.float32)
    image.pixels.foreach_get(values)
    return values.reshape(-1, 4)


def bake_maps(high_objs, low_obj, *, channels=("BASE_COLOR", "NORMAL", "ROUGHNESS", "AO"), size=1024, samples=16, margin_px=8):
    """Bake selected high meshes onto active low mesh UVs using Cycles.

    Required keys: object (low_obj), images (channel -> live Image), channels,
    size, warnings. Diagnostic extensions: channelStats (per-channel image,
    size, min/max/mean/stddev of RGB), socketLosses (explicit material/pass
    degradations), allChannelsNonEmpty (true iff every channel has finite RGBA
    pixels and measured RGB max > 1e-8). stddev is descriptive, never a pass
    threshold. A constant valid map may have zero stddev; a legitimate black/
    zero-roughness map deliberately yields allChannelsNonEmpty=false.
    BASE_COLOR and ROUGHNESS use raw-input EMIT to handle metallic materials.
    AO uses the native pass, or an AO-node EMIT fallback with socketLosses.
    New blank images get sRGB for BASE_COLOR; NORMAL/ROUGHNESS/AO get Non-Color.
    Colorspaces are set BEFORE baking, never after buffer population. No user
    cage is supplied by this interface: use_cage=false with 1% world-bbox-diagonal
    ray extrusion and unlimited ray distance. Alignment/enclosure caveats are
    reported in warnings. Inputs AND current context must be in OBJECT mode;
    EDIT mode is rejected, never entered/exited to attempt a bake. Materials,
    selection, engine, Cycles bake type/samples and bake settings restore on both
    success and failure; absent low UVs are intentionally generated and retained.
    """
    channels, size, samples, margin_px = _bake_options(channels, size, samples, margin_px)
    _mesh(low_obj)
    sources = objects_list(high_objs)
    if not sources or len({id(obj) for obj in sources}) != len(sources) or low_obj in sources:
        raise ValueError("Provide distinct high meshes, excluding low_obj")
    for obj in sources:
        _mesh(obj)
    import bpy

    if bpy.context.mode != "OBJECT":
        raise ValueError("bake_maps requires OBJECT mode on entry; current context mode is " + bpy.context.mode)
    warnings = ["No explicit cage supplied: ray extrusion is 1% of world bbox diagonal; ensure aligned high geometry surrounds the low mesh, or concavities/normal rays may miss"]
    socket_losses, images, stats = [], {}, {}
    if low_obj.data.uv_layers.active is None:
        smart_uv_rebuild(low_obj)
        warnings.append("Generated missing low-poly UVs with smart projection")
    elif _mesh_uv_diagnostics(low_obj)["uvArea"] <= 1e-12:
        raise ValueError("Low-poly active UV layer has zero area; rebuild UVs first")
    scene = bpy.context.scene
    engine, old_samples = scene.render.engine, scene.cycles.samples
    old_bake_type = getattr(scene.cycles, "bake_type", None)
    bake_settings = scene.render.bake
    bake_snapshot = {name: getattr(bake_settings, name) for name in
                     ("use_selected_to_active", "use_clear", "margin", "margin_type", "cage_extrusion",
                      "max_ray_distance", "normal_space", "normal_r", "normal_g", "normal_b",
                      "use_cage", "cage_object", "target", "save_mode", "use_split_materials",
                      "use_automatic_name", "use_pass_direct", "use_pass_indirect", "use_pass_color",
                      "use_pass_emit", "use_pass_diffuse", "use_pass_glossy", "use_pass_transmission")
                     if hasattr(bake_settings, name)}
    bounds = _bbox([point for obj in sources + [low_obj] for point in _world_vertices(obj)])
    extrusion = max(1e-5, float(np.linalg.norm(bounds["size"])) * .01)
    try:
        scene.render.engine = "CYCLES"
        scene.cycles.samples = samples
        with _temporary_bake_materials(sources + [low_obj]):
            target_nodes = []
            for material in {slot.material for slot in low_obj.material_slots}:
                node = material.node_tree.nodes.new("ShaderNodeTexImage")
                material.node_tree.nodes.active = node
                target_nodes.append(node)
            for channel in channels:
                image = bpy.data.images.new("DSH_" + low_obj.name + "_" + channel,
                                            width=size, height=size, alpha=True, float_buffer=True)
                images[channel] = image
                image.generated_type = "BLANK"
                image.colorspace_settings.name = "sRGB" if channel == "BASE_COLOR" else "Non-Color"
                for node in target_nodes:
                    node.image = image

                def bake(pass_name):
                    with object_context(sources + [low_obj], active=low_obj):
                        result = bpy.ops.object.bake(type=pass_name, use_selected_to_active=True,
                                                    use_clear=True, margin=margin_px,
                                                    cage_extrusion=extrusion, max_ray_distance=0.,
                                                    use_cage=False, cage_object="", target="IMAGE_TEXTURES",
                                                    normal_space="TANGENT", normal_r="POS_X", normal_g="POS_Y", normal_b="POS_Z",
                                                    uv_layer=low_obj.data.uv_layers.active.name)
                    if "FINISHED" not in result:
                        raise RuntimeError("Bake did not finish: " + channel + " " + repr(result))

                if channel in {"BASE_COLOR", "ROUGHNESS"}:
                    with _emission_channel(sources, channel, socket_losses):
                        bake("EMIT")
                elif channel == "NORMAL":
                    bake("NORMAL")
                else:
                    try:
                        bake("AO")
                    except (TypeError, ValueError, RuntimeError) as exc:
                        socket_losses.append({"channel": "AO", "reason": str(exc), "fallback": "AMBIENT_OCCLUSION_NODE_EMIT"})
                        warnings.append("Native AO pass unavailable/failed; used AO-node emission fallback (1m distance)")
                        with _emission_channel(sources, "AO", socket_losses):
                            bake("EMIT")
                measured = _pixel_stats(_image_pixels(image))
                stats[channel] = {"image": image.name, "size": size, **measured}
                if measured["max"] <= 1e-8:
                    warnings.append(channel + ": no nonzero RGB evidence; inspect rays/UVs (a zero roughness map can be valid)")
    except Exception:
        for image in images.values():
            bpy.data.images.remove(image)
        raise
    finally:
        scene.render.engine = engine
        scene.cycles.samples = old_samples
        if old_bake_type is not None:
            scene.cycles.bake_type = old_bake_type
        for name, value in bake_snapshot.items():
            setattr(bake_settings, name, value)
    return {"object": low_obj, "images": images, "channels": channels, "size": size,
            "warnings": warnings, "channelStats": stats, "socketLosses": socket_losses,
            "allChannelsNonEmpty": all(value["max"] > 1e-8 for value in stats.values())}


def _reference_views(views, blend_mode):
    if blend_mode not in {"FRONT_FIRST", "AVERAGE"}:
        raise ValueError("blend_mode must be FRONT_FIRST or AVERAGE")
    result = []
    for index, view in enumerate(views):
        if not isinstance(view, dict) or "image" not in view or "direction" not in view:
            raise ValueError("Each view requires image and direction")
        frame = _view_frame(view["direction"])
        name = view.get("name", str(index))
        if not isinstance(name, str) or not name:
            raise ValueError("View names must be nonempty strings")
        result.append({"image": view["image"], "direction": frame[:, 2], "name": name})
    if not result or len({view["name"] for view in result}) != len(result):
        raise ValueError("Provide nonempty uniquely named views")
    if blend_mode == "FRONT_FIRST":
        result.sort(key=lambda view: view["name"].lower() != "front")
    return result


def _sample_image(pixels, uv):
    """Bilinear reference sampling in Blender's bottom-left pixel convention."""
    height, width = pixels.shape[:2]
    coordinate = np.clip(uv * (width, height) - .5, 0, (width - 1, height - 1))
    low = np.floor(coordinate).astype(int)
    high = np.minimum(low + 1, (width - 1, height - 1))
    fraction = coordinate - low
    bottom = pixels[low[:, 1], low[:, 0]] * (1 - fraction[:, 0, None]) + pixels[low[:, 1], high[:, 0]] * fraction[:, 0, None]
    top = pixels[high[:, 1], low[:, 0]] * (1 - fraction[:, 0, None]) + pixels[high[:, 1], high[:, 0]] * fraction[:, 0, None]
    return bottom * (1 - fraction[:, 1, None]) + top * fraction[:, 1, None]


def project_views_bake(obj, views, *, size=1024, blend_mode="FRONT_FIRST", camera_gap_m=2.0):
    """Raster-bake orthographic front/side/back references onto evaluated mesh UVs.

    views: sequence of image/direction dictionaries; direction points from object
    toward camera. Optional name defaults to its original zero-based index.
    Required keys: object, images ({BASE_COLOR: live Image}), viewsApplied (blend
    order), size, warnings. Diagnostic extensions: coverageRatio (covered surface
    UV texels / all surface UV texels), perViewCoverage ([{name, coveredRatio}]).
    FRONT_FIRST prioritizes a named front then input order; later views fill only
    uncovered texels. AVERAGE blends visible samples by facing angle and alpha.
    Per-view ratios measure accepted unique texels; AVERAGE ratios may overlap.
    BVH surface-to-camera rays reject self-occlusion; gap is beyond the frontmost
    mesh extent in metres. Transparent reference pixels do not cover UVs.
    Unknown texels retain zero alpha. Coverage is measured, never inferred from
    view count. Model silhouette is fit preserving each reference aspect ratio.
    """
    _mesh(obj)
    size = _integer(size, "size", 16, 8192)
    camera_gap_m = _number(camera_gap_m, "camera_gap_m")
    views = _reference_views(views, blend_mode)
    for view in views:
        image = view["image"]
        if image is None or not hasattr(image, "pixels") or len(image.size) != 2 or min(image.size) <= 0:
            raise ValueError("Each view must contain a loaded Blender image")
    import bpy
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    warnings = ["Orthographic silhouette-fit projection; reference camera calibration is not inferred"]
    if obj.data.uv_layers.active is None:
        smart_uv_rebuild(obj)
        warnings.append("Generated missing UVs with smart projection")
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
    try:
        if mesh.uv_layers.active is None:
            raise ValueError("Evaluated mesh has no UV layer")
        world = evaluated.matrix_world
        vertices = np.asarray([tuple(world @ vertex.co) for vertex in mesh.vertices], dtype=np.float64)
        _points(vertices)
        mesh.calc_loop_triangles()
        triangles = [(list(tri.vertices), [tuple(mesh.uv_layers.active.data[i].uv) for i in tri.loops])
                     for tri in mesh.loop_triangles]
        bvh = BVHTree.FromPolygons([Vector(point) for point in vertices], [item[0] for item in triangles], all_triangles=True)
        diagonal = float(np.linalg.norm(np.ptp(vertices, axis=0)))
        epsilon = max(1e-7, diagonal * 1e-6)
        canvas = np.zeros((size * size, 4), dtype=np.float32)
        covered = np.zeros(size * size, dtype=bool)
        surface_mask = np.zeros(size * size, dtype=bool)
        # First owner wins for invalid stacked UVs. Report rather than pretend
        # multiple surfaces can be represented by one texel.
        patches = []
        overlaps = False
        for indices, uv in triangles:
            ids, barycentric = _raster_triangle(uv, size)
            if not len(ids):
                continue
            fresh = ~surface_mask[ids]
            overlaps |= bool(np.any(~fresh))
            surface_mask[ids] = True
            points = vertices[indices]
            normal = np.cross(points[1] - points[0], points[2] - points[0])
            length = np.linalg.norm(normal)
            if length <= 1e-15:
                continue
            patches.append((ids[fresh], barycentric[fresh] @ points, normal / length))
        surface_pixels = int(surface_mask.sum())
        if not surface_pixels:
            raise ValueError("Active UVs contain no rasterizable surface area")
        if overlaps:
            warnings.append("Overlapping UV surfaces detected; first surface owns ambiguous texels")
        weight_sum = np.zeros(size * size, dtype=np.float64)
        contributions = []
        for view in views:
            image = view["image"]
            width, height = map(int, image.size)
            reference = _image_pixels(image).reshape(height, width, 4)
            accepted_count = 0
            direction = view["direction"]
            # Bounds are O(vertices) once per view, not once per UV triangle.
            projection = _projection_setup(vertices, direction, width / height)
            for ids, points, normal in patches:
                if not len(ids):
                    continue
                if blend_mode == "FRONT_FIRST":
                    remaining = ~covered[ids]
                    ids, points = ids[remaining], points[remaining]
                if not len(ids):
                    continue
                uv, depth, front_plane, valid = _view_coverage(points, np.repeat(normal[None, :], len(points), axis=0),
                                                             vertices, direction, width / height, setup=projection)
                candidate = np.flatnonzero(valid)
                visible = []
                ray_direction = Vector(direction)
                for index in candidate:
                    start = Vector(points[index] + direction * epsilon)
                    distance = max(epsilon, front_plane + camera_gap_m - depth[index])
                    hit, _, _, _ = bvh.ray_cast(start, ray_direction, distance)
                    if hit is None:
                        visible.append(index)
                if not visible:
                    continue
                visible = np.asarray(visible, dtype=np.int64)
                colors = _sample_image(reference, uv[visible])
                accepted = _blend_view_pixels(canvas, covered, ids[visible], colors, mode=blend_mode,
                                              weights=np.full(len(visible), max(1e-6, float(normal @ direction))),
                                              weight_sum=weight_sum)
                accepted_count += len(accepted)
            contributions.append({"name": view["name"], "coveredRatio": accepted_count / surface_pixels})
        if blend_mode == "AVERAGE":
            canvas[covered, :3] /= weight_sum[covered, None]
        coverage = float(np.count_nonzero(covered & surface_mask) / surface_pixels)
        if coverage < .999:
            warnings.append("Reference views leave " + format((1 - coverage) * 100, ".2f") + "% of UV surface texels uncovered")
        image = bpy.data.images.new("DSH_" + obj.name + "_PROJECTED_BASE_COLOR", width=size, height=size, alpha=True, float_buffer=True)
        try:
            image.colorspace_settings.name = "sRGB"  # Before writing, never after.
            image.pixels.foreach_set(canvas.ravel())
            image.update()
        except Exception:
            bpy.data.images.remove(image)
            raise
    finally:
        evaluated.to_mesh_clear()
    return {"object": obj, "images": {"BASE_COLOR": image},
            "viewsApplied": [view["name"] for view in views], "size": size,
            "warnings": warnings, "coverageRatio": coverage, "perViewCoverage": contributions}
