"""Editable primitives, surface construction and non-destructive modifiers.

Shape conventions:
- lathe_profile(points, segments): points=[(radius, z), ...], ordered from
  bottom to top; segments is the ring subdivision count about the Z axis.
- loft_sections(sections): sections=[{"points": [(x, y, z), ...], "closed":
  True}, ...]. Every section must have the same point count and closed flag;
  matching point indices are joined. Raw point rings are also accepted as
  shorthand for closed sections. Open sections have no closing seam or caps.
"""

from math import cos, sin, pi, isfinite

from ._context import positive, count, apply_modifier


def _point(point, length=3):
    result = tuple(float(v) for v in point)
    if len(result) != length or not all(isfinite(v) for v in result):
        raise ValueError("Expected " + str(length) + " finite coordinates")
    return result


def _mesh_object(name, vertices, faces, *, location=(0, 0, 0), collection=None):
    import bpy

    mesh = bpy.data.meshes.new(name + "Mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection = collection if collection is not None else bpy.context.view_layer.active_layer_collection.collection
    collection.objects.link(obj)
    bpy.context.view_layer.update()
    obj.location = _point(location)
    return obj


def _lathe_geometry(points, segments, cap_ends=True):
    """Pure Python (radius,z) revolution with shared axis poles, no zero faces."""
    segments = count(segments, "segments")
    profile = [_point(point, 2) for point in points]
    if len(profile) < 2 or any(radius < 0 for radius, z in profile):
        raise ValueError("A profile needs >=2 non-negative radius/z pairs")
    if any(a == b for a, b in zip(profile, profile[1:])):
        raise ValueError("Adjacent profile points must differ")
    if all(radius == 0 for radius, z in profile):
        raise ValueError("Profile must include a non-zero radius")
    vertices, rings, faces = [], [], []
    for radius, z in profile:
        ring = []
        for i in range(1 if radius == 0 else segments):
            angle = 2 * pi * i / segments
            ring.append(len(vertices))
            vertices.append((radius * cos(angle), radius * sin(angle), z))
        rings.append(ring)
    for lower, upper in zip(rings, rings[1:]):
        if len(lower) == len(upper) == 1:
            raise ValueError("Adjacent axis points create no surface")
        for i in range(segments):
            j = (i + 1) % segments
            if len(lower) == 1:
                faces.append((lower[0], upper[j], upper[i]))
            elif len(upper) == 1:
                faces.append((lower[i], lower[j], upper[0]))
            else:
                faces.append((lower[i], lower[j], upper[j], upper[i]))
    if cap_ends:
        if len(rings[0]) > 1:
            faces.append(tuple(reversed(rings[0])))
        if len(rings[-1]) > 1:
            faces.append(tuple(rings[-1]))
    return vertices, faces


def _loft_geometry(sections, cap_ends=True):
    sections = list(sections)
    closed_flags = [section.get("closed", True) if isinstance(section, dict) else True
                    for section in sections]
    if any(type(flag) is not bool for flag in closed_flags) or len(set(closed_flags)) > 1:
        raise ValueError("Loft sections must share a boolean closed flag")
    closed = closed_flags[0] if closed_flags else True
    rings = [[_point(point) for point in
              (section["points"] if isinstance(section, dict) else section)]
             for section in sections]
    if len(rings) < 2 or len(rings[0]) < (3 if closed else 2):
        raise ValueError("Loft needs >=2 sections with >=3 closed or >=2 open points")
    size = len(rings[0])
    if any(len(ring) != size for ring in rings):
        raise ValueError("All loft sections must have matching vertex counts")
    vertices = [point for ring in rings for point in ring]
    faces = []
    for section in range(len(rings) - 1):
        for i in range(size if closed else size - 1):
            j = (i + 1) % size
            a, b = section * size, (section + 1) * size
            faces.append((a + i, a + j, b + j, b + i))
    if cap_ends and closed:
        faces.extend([tuple(reversed(range(size))),
                      tuple(range((len(rings) - 1) * size, len(vertices)))])
    return vertices, faces


def make_box(size=(1, 1, 1), *, name="Box", location=(0, 0, 0), collection=None):
    """Create a centred box with baked dimensions and return its mesh object."""
    if isinstance(size, (int, float)):
        size = (size,) * 3
    x, y, z = [positive(v, "size") / 2 for v in _point(size)]
    verts = [(-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z),
             (-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z)]
    faces = [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4),
             (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return _mesh_object(name, verts, faces, location=location, collection=collection)


def make_cylinder(radius=0.5, depth=1.0, segments=32, *, name="Cylinder",
                  location=(0, 0, 0), collection=None):
    """Create a capped Z-axis cylinder and return its mesh object."""
    radius, depth = positive(radius, "radius"), positive(depth, "depth")
    vertices, faces = _lathe_geometry([(radius, -depth / 2), (radius, depth / 2)], segments)
    return _mesh_object(name, vertices, faces, location=location, collection=collection)


def make_sphere(radius=0.5, segments=32, rings=16, *, name="Sphere",
                location=(0, 0, 0), collection=None):
    """Create a UV sphere with welded pole vertices; return its mesh object."""
    radius, rings = positive(radius, "radius"), count(rings, "rings", 2)
    profile = [(0.0, -radius)]
    profile.extend((radius * cos(-pi / 2 + pi * i / rings),
                    radius * sin(-pi / 2 + pi * i / rings)) for i in range(1, rings))
    profile.append((0.0, radius))
    vertices, faces = _lathe_geometry(profile, segments, cap_ends=False)
    obj = _mesh_object(name, vertices, faces, location=location, collection=collection)
    for polygon in obj.data.polygons:
        polygon.use_smooth = True
    return obj


def make_torus(major_radius=1.0, minor_radius=0.25, major_segments=48,
               minor_segments=12, *, name="Torus", location=(0, 0, 0), collection=None):
    """Create a quad torus; radii measure centreline and tube respectively."""
    major_radius = positive(major_radius, "major_radius")
    minor_radius = positive(minor_radius, "minor_radius")
    if minor_radius >= major_radius:
        raise ValueError("minor_radius must be smaller than major_radius")
    m, n = count(major_segments, "major_segments"), count(minor_segments, "minor_segments")
    vertices, faces = [], []
    for i in range(m):
        theta = 2 * pi * i / m
        for j in range(n):
            phi = 2 * pi * j / n
            radius = major_radius + minor_radius * cos(phi)
            vertices.append((radius * cos(theta), radius * sin(theta), minor_radius * sin(phi)))
    for i in range(m):
        for j in range(n):
            a, b = i * n, ((i + 1) % m) * n
            faces.append((a + j, b + j, b + (j + 1) % n, a + (j + 1) % n))
    obj = _mesh_object(name, vertices, faces, location=location, collection=collection)
    for polygon in obj.data.polygons:
        polygon.use_smooth = True
    return obj


def lathe_profile(points, segments=48, *, name="Lathe", cap_ends=True,
                  location=(0, 0, 0), collection=None):
    """Revolve ordered (radius,z) pairs about Z; return an editable mesh.

    Order the outside profile bottom-to-top for outward face winding. Axis
    endpoints become single welded poles; cap_ends closes non-axis endpoints.
    """
    vertices, faces = _lathe_geometry(points, segments, cap_ends)
    return _mesh_object(name, vertices, faces, location=location, collection=collection)


def loft_sections(sections, *, name="Loft", cap_ends=True,
                  location=(0, 0, 0), collection=None):
    """Join equally sized ordered 3D rings and return their editable mesh.

    Rings must share winding and corresponding vertex positions. For upright
    sections, counterclockwise rings ordered bottom-to-top face outwards.
    """
    vertices, faces = _loft_geometry(sections, cap_ends)
    return _mesh_object(name, vertices, faces, location=location, collection=collection)


def sweep_tube(points, radius=0.05, bevel=4, *, name="Tube", closed=False, collection=None):
    """Sweep a round bevel along 3D points; return an editable Curve object.

    radius is the tube radius; bevel is the radial bevel subdivision count.
    A POLY spline passes exactly through supplied points with capped ends.
    """
    import bpy

    path = [_point(point) for point in points]
    radius, bevel = positive(radius, "radius"), count(bevel, "bevel", 0)
    if len(path) < (3 if closed else 2):
        raise ValueError("Insufficient path points")
    curve = bpy.data.curves.new(name + "Curve", "CURVE")
    curve.dimensions = "3D"
    curve.bevel_depth, curve.bevel_resolution = radius, bevel
    curve.use_fill_caps = not closed
    spline = curve.splines.new("POLY")
    spline.points.add(len(path) - 1)
    for point, coordinate in zip(spline.points, path):
        point.co = (*coordinate, 1.0)
    spline.use_cyclic_u = bool(closed)
    obj = bpy.data.objects.new(name, curve)
    collection = collection if collection is not None else bpy.context.view_layer.active_layer_collection.collection
    collection.objects.link(obj)
    bpy.context.view_layer.update()
    return obj


def hard_surface_bevel_cut(obj, width=0.02, segments=3, angle_limit=0.5235987756,
                           *, apply=False):
    """Add angle-limited bevel cuts (optionally apply); return the mesh object."""
    if obj.type != "MESH":
        raise TypeError("Bevel requires a mesh object")
    width, segments = positive(width, "width"), count(segments, "segments", 1)
    angle_limit = positive(angle_limit, "angle_limit", zero=True)
    if angle_limit > pi:
        raise ValueError("angle_limit must be <= pi radians")
    modifier = obj.modifiers.new("Kit Bevel", "BEVEL")
    modifier.width, modifier.segments = width, segments
    modifier.limit_method, modifier.angle_limit = "ANGLE", angle_limit
    modifier.use_clamp_overlap = True
    if apply:
        apply_modifier(obj, modifier)
    return obj


def boolean_clean(obj, cutter, operation="DIFFERENCE", *, apply=True, remove_cutter=False):
    """Apply an exact boolean and weld/recalculate normals; return obj.

    A retained modifier is supported with apply=False. Cutter deletion is only
    allowed after application so a live modifier never loses its operand.
    """
    import bpy

    if obj.type != "MESH" or cutter.type != "MESH" or obj == cutter:
        raise ValueError("Boolean requires two distinct mesh objects")
    if operation not in {"DIFFERENCE", "UNION", "INTERSECT"}:
        raise ValueError("Unsupported boolean operation")
    if remove_cutter and not apply:
        raise ValueError("Cannot remove cutter while boolean remains live")
    modifier = obj.modifiers.new("Kit Boolean", "BOOLEAN")
    modifier.object, modifier.operation, modifier.solver = cutter, operation, "EXACT"
    if apply:
        apply_modifier(obj, modifier)
        _weld(obj, 1e-6)
        if remove_cutter:
            bpy.data.objects.remove(cutter, do_unlink=True)
    return obj


def _weld(obj, distance):
    import bmesh

    if obj.mode != "OBJECT":
        raise ValueError("Mesh data operations require OBJECT mode")
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=distance)
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()


def mirror_and_weld(obj, axis="X", merge_distance=0.001, *, bisect=True, apply=False):
    """Mirror about the local origin with seam welding; return the mesh object."""
    if obj.type != "MESH" or axis.upper() not in {"X", "Y", "Z"}:
        raise ValueError("Mirror requires a mesh and axis X/Y/Z")
    distance = positive(merge_distance, "merge_distance", zero=True)
    index = "XYZ".index(axis.upper())
    modifier = obj.modifiers.new("Kit Mirror", "MIRROR")
    modifier.use_axis = tuple(i == index for i in range(3))
    modifier.use_bisect_axis = tuple(bisect and i == index for i in range(3))
    modifier.use_clip, modifier.use_mirror_merge = True, True
    modifier.merge_threshold = distance
    if apply:
        apply_modifier(obj, modifier)
    return obj
