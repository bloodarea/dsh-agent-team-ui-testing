"""Bounded rigid-body and cloth setup plus wall-clock-limited frame stepping."""

from math import isfinite
from time import monotonic

from ._context import object_context

MAX_SIMULATION_FRAMES = 250
MAX_TIMEOUT_MS = 10_000


def setup_rigid_body(obj, body_type="PASSIVE", shape="CONVEX_HULL", mass=1.0):
    """Add/configure one rigid body. ``body_type`` and ``shape`` are strict enums."""
    import bpy

    body_type = str(body_type).upper()
    shape = str(shape).upper()
    if body_type not in {"PASSIVE", "ACTIVE"}:
        raise ValueError("body_type must be PASSIVE or ACTIVE")
    if shape not in {"CONVEX_HULL", "MESH", "BOX"}:
        raise ValueError("shape must be CONVEX_HULL, MESH, or BOX")
    mass = float(mass)
    if not isfinite(mass) or mass <= 0:
        raise ValueError("mass must be finite and positive")
    if getattr(obj, "type", None) != "MESH":
        raise ValueError("rigid body setup requires a mesh object")
    if getattr(obj, "rigid_body", None) is None:
        with object_context([obj]):
            bpy.ops.rigidbody.object_add()
    rigid = getattr(obj, "rigid_body", None)
    if rigid is None:
        raise RuntimeError("Blender did not create a rigid body")
    rigid.type = body_type
    rigid.collision_shape = shape
    if body_type == "ACTIVE":
        rigid.mass = mass
    return rigid


def setup_cloth_with_pin(obj, pin_group, stiffness):
    """Create a cloth modifier and bind pin stiffness to an existing vertex group."""
    if getattr(obj, "type", None) != "MESH":
        raise ValueError("cloth setup requires a mesh object")
    if not isinstance(pin_group, str) or not pin_group:
        raise ValueError("pin_group must be an existing vertex group name")
    stiffness = float(stiffness)
    if not isfinite(stiffness) or not 0 <= stiffness <= 50_000:
        raise ValueError("stiffness must be finite and between 0 and 50000")
    groups = getattr(obj, "vertex_groups", None)
    group = groups.get(pin_group) if groups is not None else None
    if group is None:
        raise ValueError("Pin vertex group does not exist: " + pin_group)
    modifier = obj.modifiers.new(name="DSH Cloth", type="CLOTH")
    try:
        settings = modifier.settings
        settings.vertex_group_mass = group.name
        settings.pin_stiffness = stiffness
        return modifier
    except Exception:
        obj.modifiers.remove(modifier)
        raise


def step_simulation_bounded(start_frame, end_frame, max_ms=10_000):
    """Advance scene frames sequentially without baking or writing cache files.

    At most 250 frames are attempted. ``max_ms`` is a soft per-frame deadline:
    an individual Blender evaluation cannot be interrupted, so elapsed time is
    checked between frame evaluations. Returns actual frame list, truncation
    flag/reason and elapsed milliseconds.
    """
    if int(start_frame) != start_frame or int(end_frame) != end_frame:
        raise ValueError("frame range values must be integers")
    start_frame, end_frame = int(start_frame), int(end_frame)
    if end_frame < start_frame:
        raise ValueError("end_frame must be >= start_frame")
    max_ms = float(max_ms)
    if not isfinite(max_ms) or max_ms <= 0 or max_ms > MAX_TIMEOUT_MS:
        raise ValueError("max_ms must be finite and in (0, 10000]")
    count = end_frame - start_frame + 1
    if count <= 0:
        raise ValueError("frame range must be non-empty")
    import bpy

    scene = bpy.context.scene
    frames = []
    truncated = False
    reason = None
    frame_limit = min(count, MAX_SIMULATION_FRAMES)
    if count > MAX_SIMULATION_FRAMES:
        truncated, reason = True, "frame_limit"
    started = monotonic()
    deadline = started + max_ms / 1000.0
    for offset in range(frame_limit):
        if monotonic() >= deadline:
            truncated, reason = True, "timeout"
            break
        current = start_frame + offset
        scene.frame_set(current)
        bpy.context.view_layer.update()
        frames.append(current)
        if monotonic() >= deadline and offset + 1 < frame_limit:
            truncated, reason = True, "timeout"
            break
    elapsed = (monotonic() - started) * 1000.0
    if len(frames) < count and reason is None:
        truncated, reason = True, "frame_limit"
    return {"frames": frames, "advancedFrames": len(frames), "truncated": truncated,
            "truncationReason": reason, "elapsedMs": elapsed,
            "startFrame": start_frame, "endFrame": end_frame}


def _finite_positive(value, name, *, zero=False):
    """Validate a finite distance-like parameter without importing Blender."""
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(name + " must be a finite number") from error
    if not isfinite(value) or (value < 0 if zero else value <= 0):
        bound = "non-negative" if zero else "positive"
        raise ValueError(name + " must be finite and " + bound)
    return value


def _cape_parameters(shoulder_width, length, thickness, softness, mass,
                     columns, rows, settle_frames, max_ms):
    """Normalize and bound :func:`create_cape` arguments for pure tests."""
    shoulder_width = _finite_positive(shoulder_width, "shoulder_width")
    length = _finite_positive(length, "length")
    thickness = _finite_positive(thickness, "thickness")
    softness = _finite_positive(softness, "softness", zero=True)
    if softness > 1:
        raise ValueError("softness must be between 0 and 1")
    mass = _finite_positive(mass, "mass")
    for value, name in ((columns, "columns"), (rows, "rows"),
                        (settle_frames, "settle_frames")):
        if int(value) != value or int(value) < 1:
            raise ValueError(name + " must be a positive integer")
    columns, rows, settle_frames = int(columns), int(rows), int(settle_frames)
    if columns < 3 or rows < 3:
        raise ValueError("columns and rows must be at least 3")
    if columns * rows > 20_000:
        raise ValueError("cape grid exceeds the 20,000 vertex budget")
    max_ms = float(max_ms)
    if not isfinite(max_ms) or max_ms <= 0 or max_ms > MAX_TIMEOUT_MS:
        raise ValueError("max_ms must be finite and in (0, 10000]")
    return {"shoulder_width": shoulder_width, "length": length,
            "thickness": thickness, "softness": softness, "mass": mass,
            "columns": columns, "rows": rows,
            "settle_frames": settle_frames, "max_ms": max_ms}


def _cape_grid(centre_x, shoulder_z, back_y, *, shoulder_width, length,
               softness, columns, rows, clearance=0.004):
    """Build a non-planar, connected cape surface in world metres.

    The top row is the shoulder line.  The lower rows widen slightly, bow away
    from the back and receive a smooth sinusoidal fold field; all of these
    terms are continuous so the mesh remains suitable for cloth simulation.
    """
    from math import pi, sin

    vertices = []
    for row in range(rows):
        # Concentrate samples around the pin/free transition rather than adding
        # a horizontal hinge with the same large rest-length as the hem cells.
        t = (row / (rows - 1)) ** 1.35
        width = shoulder_width * (1.0 + 0.10 * t)
        sag = length * (0.015 + 0.12 * softness) * t ** 1.35
        hem_bow = length * 0.018 * softness * t * t
        for column in range(columns):
            u = column / (columns - 1)
            nx = 2.0 * u - 1.0
            # Folds vanish at the shoulder seam and at the side edges, avoiding
            # a serrated silhouette while retaining visible back-surface depth.
            # Fixed column phase makes ridges run down gravity, without a
            # diagonal/central phase inversion that can shade as a dark seam.
            fold = (length * 0.012 * softness * (1.0 - nx * nx)
                    * t * t * (3.0 - 2.0 * t) * sin(4.0 * pi * u))
            edge_drape = length * 0.010 * softness * (1.0 - nx * nx) * t
            x = centre_x + nx * width
            z = shoulder_z - length * t - hem_bow * (1.0 - 0.55 * abs(nx))
            y = back_y + clearance + sag + fold + edge_drape
            vertices.append((x, y, z))
    faces = []
    for row in range(rows - 1):
        for column in range(columns - 1):
            a = row * columns + column
            b = a + 1
            d = (row + 1) * columns + column
            c = d + 1
            faces.append((a, b, c, d))
    return vertices, faces


def _cape_prop(obj, key, value):
    """Set an ID property when running in Blender, and stay mock-friendly."""
    try:
        obj[key] = value
    except (TypeError, AttributeError, KeyError):
        setattr(obj, key.replace(".", "_"), value)


def _world_bounds(body_obj):
    """Return world-space bounds using the object box or mesh vertices."""
    from mathutils import Vector

    points = []
    for point in getattr(body_obj, "bound_box", ()) or ():
        points.append(tuple(body_obj.matrix_world @ Vector(point)))
    if not points:
        for vertex in getattr(getattr(body_obj, "data", None), "vertices", ()):
            points.append(tuple(body_obj.matrix_world @ vertex.co))
    if not points:
        raise ValueError("body_obj must contain a mesh bounding box")
    return tuple(min(point[index] for point in points) for index in range(3)), \
        tuple(max(point[index] for point in points) for index in range(3))


def _body_prop(body_obj, key, default=None):
    getter = getattr(body_obj, "get", None)
    if getter is None:
        return default
    try:
        return getter(key, default)
    except TypeError:
        return default


def _cape_shoulder_line(body_obj, low, high):
    """Return world-space shoulder midpoint, width and estimated back depth."""
    from mathutils import Vector

    anchors = _body_prop(body_obj, "kit.anchors", {}) or {}
    try:
        left = body_obj.matrix_world @ Vector(anchors["shoulder.L"])
        right = body_obj.matrix_world @ Vector(anchors["shoulder.R"])
        return ((left.x + right.x) * 0.5, (left.z + right.z) * 0.5,
                abs(left.x - right.x), (left.y + right.y) * 0.5)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return ((low[0] + high[0]) * 0.5,
                high[2] - (high[2] - low[2]) * 0.18,
                (high[0] - low[0]) * 0.72, high[1])


def _fit_cape_top_edge(body_obj, vertices, columns, shoulder_z, back_y, clearance,
                       fit_rows=1):
    """Ray-fit the seam and its pin transition to the evaluated back surface."""
    import bpy
    from mathutils import Vector

    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = body_obj.evaluated_get(depsgraph)
    matrix = evaluated.matrix_world
    inverse = matrix.inverted()
    _, bounds_high = _world_bounds(body_obj)
    ray_origin_y = max(bounds_high[1], back_y) + 1.0
    for index in range(min(len(vertices), columns * fit_rows)):
        x, _, z = vertices[index]
        origin_world = Vector((x, ray_origin_y, z if z else shoulder_z))
        origin_local = inverse @ origin_world
        direction_local = (inverse.to_3x3() @ Vector((0, -1, 0))).normalized()
        try:
            hit, location, normal, _ = evaluated.ray_cast(
                origin_local, direction_local, distance=10.0, depsgraph=depsgraph)
        except TypeError:
            hit, location, normal, _ = evaluated.ray_cast(
                origin_local, direction_local, distance=10.0)
        if not hit:
            continue
        surface = matrix @ location
        normal_world = matrix.to_3x3().inverted().transposed() @ normal
        normal_world.normalize()
        pinned = surface + normal_world * clearance
        vertices[index] = (pinned.x, pinned.y, pinned.z)
    return vertices


def _fit_cape_release_band(body_obj, vertices, columns, rows, shoulder_z, back_y,
                           clearance):
    """Fit three UNPINNED rows too, then fade the last correction with C1 ease.

    This changes the initial surface at the pin/free boundary, rather than
    relying on pin stiffness to pull embedded free rows out of the collider.
    The final hem is always untouched. Small grids retain the legacy seam fit.
    """
    if rows < 8:
        return vertices
    original = list(vertices)
    fit_rows = min(7, rows - 1)
    fitted = _fit_cape_top_edge(body_obj, list(vertices), columns, shoulder_z,
                                back_y, clearance, fit_rows=fit_rows)
    fade_rows = min(4, rows - fit_rows - 1)
    for column in range(columns):
        last = (fit_rows - 1) * columns + column
        delta = tuple(fitted[last][axis] - original[last][axis] for axis in range(3))
        for step in range(1, fade_rows + 1):
            s = step / (fade_rows + 1)
            weight = 1.0 - s * s * (3.0 - 2.0 * s)
            index = (fit_rows - 1 + step) * columns + column
            fitted[index] = tuple(original[index][axis] + delta[axis] * weight
                                  for axis in range(3))
    return fitted


def create_cape(body_obj, *, shoulder_width=None, length=None, thickness=0.006,
                softness=0.65, mass=0.35, columns=17, rows=41,
                settle_frames=24, max_ms=10_000, clearance=0.004,
                name="Cape"):
    """Create an independent, thick, pinned and simulated free-hanging cape.

    ``body_obj`` must be one mesh in Object mode.  The generated grid is placed
    just behind its upper back, with a continuous fold field rather than a box
    primitive.  If ``body_obj`` has an ARMATURE modifier, the same rig is added
    before CLOTH so the shoulder seam follows bone motion while the cloth keeps
    its own gravity/inertia. ``PIN_Collar`` retains the 1/.75/.5/.25 release
    weights; three additional UNPINNED rows are fitted to the back, followed by
    a smooth fade into the free surface. The default 41 rows concentrate samples
    near this transition. Fixed column-phase folds provide a longitudinal rest
    guide. Fitting includes half the Solidify thickness in its clearance budget.
    The hem stays free even on small grids. Solidify closes the open boundary.
    These are geometric/solver changes, not a guarantee of a visual result:
    horizontal roll, central dark seam and target-frame collisions still require
    evaluated BVH and rendered inspection in Blender.

    ``shoulder_width`` and ``length`` are world metres.  ``softness`` is 0..1,
    ``mass`` is kilograms, and ``settle_frames`` is bounded by
    :func:`step_simulation_bounded` (``max_ms`` is capped at 10000ms).  The
    cloth modifier is intentionally retained after settling; callers may apply
    it in a Blender context when a frozen export is required.  This helper does
    not guarantee collision-free extreme poses: validate rest and target frames
    with BVH/signed-distance checks, especially around raised arms.
    """
    bodies = [body_obj] if body_obj is not None else []
    if len(bodies) != 1 or getattr(body_obj, "type", None) != "MESH":
        raise ValueError("body_obj must be one mesh object")
    if getattr(body_obj, "mode", "OBJECT") != "OBJECT":
        raise ValueError("body_obj must be in OBJECT mode")
    low, high = _world_bounds(body_obj)
    anchor_x, anchor_z, anchor_width, anchor_back_y = _cape_shoulder_line(body_obj, low, high)
    if length is None:
        length = (high[2] - low[2]) * 0.46
    if shoulder_width is None:
        shoulder_width = anchor_width if anchor_width > 0 else (high[0] - low[0]) * 0.72
    params = _cape_parameters(shoulder_width, length, thickness, softness, mass,
                               columns, rows, settle_frames, max_ms)
    clearance = _finite_positive(clearance, "clearance", zero=True)
    import bpy

    centre_x = anchor_x
    shoulder_z = anchor_z
    back_y = anchor_back_y
    vertices, faces = _cape_grid(centre_x, shoulder_z, back_y,
                                 shoulder_width=params["shoulder_width"],
                                 length=params["length"], softness=params["softness"],
                                 columns=params["columns"], rows=params["rows"],
                                 clearance=clearance)
    vertices = _fit_cape_release_band(body_obj, vertices, params["columns"],
                                       params["rows"], shoulder_z, back_y,
                                       clearance + params["thickness"] * 0.5)
    vertices = _fit_cape_top_edge(body_obj, vertices, params["columns"],
                                  shoulder_z, back_y,
                                  clearance + params["thickness"] * 0.5,
                                  fit_rows=min(4, params["rows"] - 1))
    mesh = bpy.data.meshes.new(name + "Mesh")
    obj = None
    try:
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        collection = (body_obj.users_collection[0]
                      if getattr(body_obj, "users_collection", None)
                      else bpy.context.collection)
        collection.objects.link(obj)
        pin = obj.vertex_groups.new(name="PIN_Collar")
        # Release the seam gradually: an immediately free second row folds
        # sharply across the upper back when gravity first loads the cloth.
        # Keep at least the hem free even on the smallest supported grid.
        for row, weight in enumerate((1.0, 0.75, 0.5, 0.25)[:params["rows"] - 1]):
            indices = list(range(row * params["columns"],
                                 (row + 1) * params["columns"]))
            pin.add(indices, weight, "REPLACE")

        rig = None
        for modifier in getattr(body_obj, "modifiers", ()):
            if getattr(modifier, "type", None) == "ARMATURE" and getattr(modifier, "object", None):
                rig = modifier.object
                break
        if rig is not None:
            armature = obj.modifiers.new("Cape Armature", "ARMATURE")
            armature.object = rig
            bone_names = {bone.name for bone in getattr(getattr(rig, "data", None), "bones", ())}
            deform_names = [name for name in ("chest", "clavicle.L", "clavicle.R")
                            if name in bone_names]
            groups = {bone: obj.vertex_groups.new(name=bone) for bone in deform_names}
            for index, point in enumerate(vertices):
                nx = ((point[0] - centre_x) / max(params["shoulder_width"] * 0.5, 1e-8))
                side = "clavicle.L" if nx > 0.15 else "clavicle.R" if nx < -0.15 else "chest"
                target = groups.get(side) or groups.get("chest")
                if target is not None:
                    target.add([index], 1.0, "REPLACE")

        cloth = setup_cloth_with_pin(obj, "PIN_Collar", 35_000.0 * (0.4 + params["softness"]))
        settings = cloth.settings
        for attribute, value in (
                ("quality", 12), ("bending_model", "ANGULAR"),
                ("mass", params["mass"]),
                ("air_damping", 2.0),
                ("tension_stiffness", 12.0 + 28.0 * (1.0 - params["softness"])),
                ("compression_stiffness", 10.0 + 24.0 * (1.0 - params["softness"])),
                ("shear_stiffness", 8.0 + 20.0 * (1.0 - params["softness"])),
                ("bending_stiffness", 0.35 + 2.5 * (1.0 - params["softness"])),
                ("tension_damping", 5.0), ("compression_damping", 5.0),
                ("shear_damping", 4.0), ("bending_damping", 0.5)):
            try:
                setattr(settings, attribute, value)
            except (AttributeError, TypeError):
                pass
        try:
            settings.vertex_group_mass = "PIN_Collar"
            settings.pin_stiffness = 35_000.0 * (0.4 + params["softness"])
        except (AttributeError, TypeError):
            pass

        solid = obj.modifiers.new("Cape Thickness", "SOLIDIFY")
        solid.thickness = params["thickness"]
        solid.offset = 0.0
        solid.use_rim = True
        try:
            solid.use_even_offset = False
            solid.use_quality_normals = True
        except AttributeError:
            pass
        for polygon in getattr(mesh, "polygons", ()):
            polygon.use_smooth = True

        # A collider keeps the first settling pass from falling through the body;
        # failure is non-fatal for hosts that do not expose COLLISION modifiers.
        try:
            if not any(getattr(modifier, "type", None) == "COLLISION"
                       for modifier in getattr(body_obj, "modifiers", ())):
                body_obj.modifiers.new("Cape Collision", "COLLISION")
        except (AttributeError, TypeError, RuntimeError):
            pass

        _cape_prop(obj, "kit.role", "cape")
        _cape_prop(obj, "kit.body", body_obj.name)
        for key, value in (("kit.shoulder_width", params["shoulder_width"]),
                           ("kit.length", params["length"]),
                           ("kit.thickness", params["thickness"]),
                           ("kit.softness", params["softness"]),
                           ("kit.mass", params["mass"]),
                           ("kit.clearance", clearance)):
            _cape_prop(obj, key, value)
        scene = bpy.context.scene
        start = max(1, int(getattr(scene, "frame_current", 1)))
        result = step_simulation_bounded(start, start + params["settle_frames"] - 1,
                                         max_ms=params["max_ms"])
        _cape_prop(obj, "kit.simulation_frames", result["advancedFrames"])
        _cape_prop(obj, "kit.simulation_truncated", bool(result["truncated"]))
        _cape_prop(obj, "kit.simulation_reason", result["truncationReason"] or "settled")
        bpy.context.view_layer.update()
        return obj
    except Exception:
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
        if getattr(mesh, "users", 0) == 0:
            bpy.data.meshes.remove(mesh)
        raise
