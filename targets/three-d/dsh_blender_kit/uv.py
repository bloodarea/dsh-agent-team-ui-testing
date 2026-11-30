"""Context-scoped UV layer creation, smart projection and island packing."""

from math import radians, isfinite

from ._context import objects_list, object_context, positive


def ensure_uv_layer(obj, name="UVMap"):
    """Return (and activate) a named UV layer, creating it only when missing."""
    if obj.type != "MESH" or obj.mode != "OBJECT":
        raise ValueError("UV layer creation requires a mesh in OBJECT mode")
    if not isinstance(name, str) or not name:
        raise ValueError("UV layer name must be a non-empty string")
    layer = obj.data.uv_layers.get(name)
    if layer is None:
        layer = obj.data.uv_layers.new(name=name)
    obj.data.uv_layers.active = layer
    return layer


def _meshes(objs):
    result = objects_list(objs)
    if not result or any(obj.type != "MESH" for obj in result):
        raise ValueError("UV operations require one or more mesh objects")
    if any(obj.mode != "OBJECT" for obj in result):
        raise ValueError("UV operations require OBJECT mode on entry")
    # Shared mesh datablocks must not be processed twice in multi-object edit.
    unique = []
    for obj in result:
        if not any(obj.data == other.data for other in unique):
            unique.append(obj)
    return unique


def smart_uv_project(objs, angle_limit=66.0, island_margin=0.02):
    """Smart-project all mesh faces; angle_limit is degrees [0,89].

    Creates missing UV layers and returns the processed mesh-object list.
    Operator context, object selection and the active object are restored.
    """
    import bpy

    angle = float(angle_limit)
    margin = positive(island_margin, "island_margin", zero=True)
    if not isfinite(angle) or not 0 <= angle <= 89 or margin > 1:
        raise ValueError("angle_limit must be [0,89] degrees and island_margin [0,1]")
    meshes = _meshes(objs)
    for obj in meshes:
        if obj.data.uv_layers.active is None:
            ensure_uv_layer(obj)
    with object_context(meshes, mode="EDIT"):
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=radians(angle), island_margin=margin,
                                 correct_aspect=True, scale_to_bounds=False)
    return meshes


def pack_islands(objs, island_margin=0.02, *, rotate=True):
    """Pack selected meshes' UV islands into 0..1; return the mesh-object list.

    All faces are packed together across meshes. The UV-select-sync preference
    is restored even if the operator fails; UV layers must already exist.
    """
    import bpy

    margin = positive(island_margin, "island_margin", zero=True)
    if margin > 1:
        raise ValueError("island_margin must be <=1")
    meshes = _meshes(objs)
    if any(obj.data.uv_layers.active is None for obj in meshes):
        raise ValueError("Create or unwrap a UV layer before packing")
    settings = bpy.context.scene.tool_settings
    previous_sync = settings.use_uv_select_sync
    try:
        settings.use_uv_select_sync = True
        with object_context(meshes, mode="EDIT"):
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.uv.pack_islands(rotate=bool(rotate), margin=margin,
                                    scale=True, merge_overlap=False)
    finally:
        settings.use_uv_select_sync = previous_sync
    return meshes


def uv_stats(obj):
    """Return layer count, out-of-bounds flag, approximate UV coverage and zero-area islands.

    Coverage is the summed absolute UV polygon area clamped to [0,1]; it is an
    estimate and does not subtract overlapping faces. Islands are connected by
    shared UV edges rounded to six decimal places, suitable for QA diagnostics.
    """
    if getattr(obj, "type", None) != "MESH":
        raise ValueError("uv_stats requires a mesh object")
    layers = obj.data.uv_layers
    layer_count = len(layers)
    layer = getattr(layers, "active", None) or (layers[0] if layer_count else None)
    if layer is None:
        return {"uvLayerCount": layer_count, "hasOutOfBoundsUv": False,
                "estimatedCoverage": 0.0, "zeroAreaIslandCount": 0}

    coordinates = []
    faces = []
    loop_data = layer.data
    for polygon in obj.data.polygons:
        loop_indices = list(polygon.loop_indices)
        points = []
        for index in loop_indices:
            uv = loop_data[index].uv
            point = (float(uv[0]), float(uv[1]))
            coordinates.append(point)
            points.append(point)
        faces.append(points)

    def area(points):
        if len(points) < 3:
            return 0.0
        return abs(sum(points[i][0] * points[(i + 1) % len(points)][1]
                       - points[(i + 1) % len(points)][0] * points[i][1]
                       for i in range(len(points))) * 0.5)

    face_areas = [area(points) for points in faces]
    parent = list(range(len(faces)))

    def root(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def join(first, second):
        a, b = root(first), root(second)
        if a != b:
            parent[b] = a

    edge_owner = {}
    for face_index, points in enumerate(faces):
        for start, end in zip(points, points[1:] + points[:1]):
            a = (round(start[0], 6), round(start[1], 6))
            b = (round(end[0], 6), round(end[1], 6))
            edge = tuple(sorted((a, b)))
            if edge in edge_owner:
                join(face_index, edge_owner[edge])
            else:
                edge_owner[edge] = face_index
    island_area = {}
    for index, face_area in enumerate(face_areas):
        key = root(index)
        island_area[key] = island_area.get(key, 0.0) + face_area
    zero_area = sum(value <= 1e-12 for value in island_area.values())
    out_of_bounds = any(u < 0.0 or u > 1.0 or v < 0.0 or v > 1.0
                        for u, v in coordinates)
    return {"uvLayerCount": layer_count, "hasOutOfBoundsUv": bool(out_of_bounds),
            "estimatedCoverage": min(1.0, sum(face_areas)),
            "zeroAreaIslandCount": int(zero_area)}
