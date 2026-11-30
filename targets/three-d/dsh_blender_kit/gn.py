"""Bounded Geometry Nodes constructors for Blender 5.3.

All Blender access is deferred until a recipe is called. Every returned
modifier is constrained to a 20,000-instance budget and uses checked RNA
socket identifiers instead of translated labels where an identifier exists.
"""

from math import ceil, isfinite

MAX_INSTANCES = 20_000

# Blender 5.3.0 measured interface identifier -> modifier RNA value mapping.
# NodesModifier itself has no IDProperties; the key belongs to properties.inputs.
# These inventories document the measured recipes, not keys to hard-code at runtime.
BLENDER_530_MEASURED_MODIFIER_INPUTS = {
    "scatter_on_surface": (
        ("Instance Collection", "Socket_2", "properties.inputs.Socket_2.value", "NodeSocketCollection"),
        ("Density", "Socket_3", "properties.inputs.Socket_3.value", "NodeSocketFloat"),
        ("Seed", "Socket_4", "properties.inputs.Socket_4.value", "NodeSocketInt"),
    ),
    "curve_array": (
        ("Instance Object", "Socket_2", "properties.inputs.Socket_2.value", "NodeSocketObject"),
    ),
}
# Blender 5.3.0 measured native-node inputs (not modifier interface inputs).
BLENDER_530_MEASURED_NODE_INPUTS = (
    ("GeometryNodeMeshGrid", "Size X", "NodeSocketFloatDistance"),
    ("GeometryNodeMeshGrid", "Size Y", "NodeSocketFloatDistance"),
    ("GeometryNodeDistributePointsOnFaces", "Density", "NodeSocketFloat"),
    ("FunctionNodeCompare", "A", "NodeSocketInt"),
    ("FunctionNodeCompare", "B", "NodeSocketInt"),
    ("GeometryNodeResampleCurve", "Mode", "NodeSocketMenu"),
)

# Explicitly permits dimensioned and undimensioned float sockets only where a
# recipe consumes a length value (observed on Blender 5.3 GeometryNodeMeshGrid).
FLOAT_OR_DISTANCE_SOCKET_TYPES = frozenset({"NodeSocketFloat", "NodeSocketFloatDistance"})


class InstanceLimitError(ValueError):
    """Raised when a Geometry Nodes recipe exceeds its hard instance budget."""

    code = "INSTANCE_LIMIT_EXCEEDED"


def _finite(value, name, *, positive=False):
    value = float(value)
    if not isfinite(value) or (positive and value <= 0):
        raise ValueError(name + " must be finite" + (" and positive" if positive else ""))
    return value


def _int(value, name, minimum=1):
    result = int(value)
    if result != value or result < minimum:
        raise ValueError(name + " must be an integer >= " + str(minimum))
    return result


def _socket(sockets, identifier, expected_type=None, owner="node"):
    for socket in sockets:
        if getattr(socket, "identifier", None) == identifier:
            actual = (getattr(socket, "bl_socket_idname", None)
                      or getattr(socket, "bl_idname", None)
                      or getattr(socket, "type", None))
            if expected_type and actual:
                expected_types = ((expected_type,) if isinstance(expected_type, str)
                                  else tuple(sorted(expected_type)))
                accepted = {alias for kind in expected_types
                            for alias in (kind, kind.removeprefix("NodeSocket"))}
                if actual not in accepted:
                    expected_label = (expected_types[0] if len(expected_types) == 1
                                      else "one of " + ", ".join(expected_types))
                    raise RuntimeError(owner + "." + identifier + " has type " + str(actual)
                                       + "; expected " + expected_label)
            return socket
    raise RuntimeError("Blender 5.3 required socket identifier is unavailable: "
                       + owner + "." + identifier)


def _interface(tree, name, direction, socket_type, default=None):
    socket = tree.interface.new_socket(name=name, in_out=direction, socket_type=socket_type)
    if getattr(socket, "socket_type", None) != socket_type:
        raise RuntimeError("Geometry Nodes interface socket " + name + " requires " + socket_type)
    identifier = getattr(socket, "identifier", None)
    if not identifier:
        raise RuntimeError("Blender did not assign an identifier to interface socket " + name)
    if default is not None:
        socket.default_value = default
    return identifier


def _node(tree, node_type, label):
    try:
        node = tree.nodes.new(node_type)
    except Exception as exc:
        raise RuntimeError("Blender 5.3 Geometry Nodes type is unavailable: " + node_type) from exc
    node.label = label
    return node


def _link(tree, source, output_id, target, input_id, out_type=None, in_type=None):
    output = _socket(source.outputs, output_id, out_type, source.bl_idname)
    input_socket = _socket(target.inputs, input_id, in_type, target.bl_idname)
    tree.links.new(output, input_socket)


def _start(bpy, obj, name):
    tree = bpy.data.node_groups.new(name, "GeometryNodeTree")
    in_id = _interface(tree, "Geometry", "INPUT", "NodeSocketGeometry")
    out_id = _interface(tree, "Geometry", "OUTPUT", "NodeSocketGeometry")
    group_in = _node(tree, "NodeGroupInput", "Input")
    group_out = _node(tree, "NodeGroupOutput", "Output")
    modifier = obj.modifiers.new(name=name, type="NODES")
    modifier.node_group = tree
    return tree, modifier, group_in, group_out, in_id, out_id


def _modifier_value(modifier, name, value, *, expected_socket_id=None):
    """Resolve a named input to an existing value path before assigning it.

    Blender 5.3 moved modifier inputs from IDProperties to dynamic RNA under
    properties.inputs. Never create an arbitrary IDProperty or try unrelated
    keys: a successful arbitrary-key write would not prove an input was set.
    """
    tree = getattr(modifier, "node_group", None)
    interface = [item for item in getattr(getattr(tree, "interface", None), "items_tree", ())
                 if getattr(item, "item_type", "SOCKET") == "SOCKET"
                 and getattr(item, "in_out", None) == "INPUT"]
    named = [item for item in interface if item.name == name]
    interface_names = {item.identifier: item.name for item in interface}
    attempted = []
    available = []

    def fail(reason):
        return RuntimeError("Geometry Nodes modifier input " + repr(name) + ": " + reason
                            + "; attempted paths=" + repr(attempted)
                            + "; available inputs=" + repr(available)
                            + "; interface inputs=" + repr(list(interface_names.items())))

    inputs = getattr(getattr(modifier, "properties", None), "inputs", None)
    if inputs is not None:
        properties = getattr(getattr(inputs, "bl_rna", None), "properties", ())
        keys = [prop.identifier for prop in properties]
        available = [(key, interface_names.get(key, getattr(getattr(inputs, key, None), "name", None)))
                     for key in keys]
        candidates = []
        if expected_socket_id in keys and any(item.identifier == expected_socket_id for item in named):
            candidates.append(expected_socket_id)
        candidates.extend(item.identifier for item in named if item.identifier not in candidates)
        # Dynamic RNA can expose a renamed identifier; only an exact input-name
        # match permits this fallback, never its position in the property list.
        candidates.extend(key for key, actual_name in available
                          if actual_name == name and key not in candidates)
        for key in candidates:
            path = "modifier.properties.inputs." + key + ".value"
            attempted.append(path)
            if key not in keys:
                continue
            target = getattr(inputs, key, None)
            if target is None or not hasattr(target, "value"):
                continue
            try:
                target.value = value
            except Exception as exc:
                raise fail("resolved RNA value assignment failed: " + str(exc)) from exc
            return path
        raise fail("no existing RNA value matches the requested name")

    # Older Blender versions use existing modifier IDProperties. Enumerate them
    # first so a stale interface identifier cannot silently create a bogus key.
    try:
        keys = list(modifier.keys())
    except Exception as exc:
        attempted.append("modifier.keys()")
        raise fail("cannot enumerate legacy input keys: " + str(exc)) from exc
    available = [(key, interface_names.get(key)) for key in keys]
    candidates = []
    if expected_socket_id in keys and interface_names.get(expected_socket_id) == name:
        candidates.append(expected_socket_id)
    candidates.extend(item.identifier for item in named if item.identifier not in candidates)
    for key in candidates:
        attempted.append("modifier[" + repr(key) + "]")
        if key not in keys:
            continue
        try:
            modifier[key] = value
        except Exception as exc:
            raise fail("resolved legacy value assignment failed: " + str(exc)) from exc
        return attempted[-1]
    raise fail("no existing legacy input key matches the requested name")


def _rollback(bpy, obj, tree, modifier):
    try:
        obj.modifiers.remove(modifier)
    except Exception:
        pass
    try:
        bpy.data.node_groups.remove(tree, do_unlink=True)
    except Exception:
        pass


def _finish(tree, group_out, output_id, node, output="Geometry"):
    _link(tree, node, output, group_out, output_id, "NodeSocketGeometry", "NodeSocketGeometry")


def _mesh(obj, name):
    if getattr(obj, "type", None) != "MESH":
        raise ValueError(name + " must be a mesh object")


def _area(obj):
    polygons = getattr(getattr(obj, "data", None), "polygons", None)
    if polygons is None:
        raise ValueError("Surface scatter requires mesh polygons with area data")
    result = sum(float(face.area) for face in polygons)
    if not isfinite(result) or result <= 0:
        raise ValueError("Surface scatter requires positive finite mesh surface area")
    return result


def _cap_points(tree, points_node):
    """Trim generated points by their integer index before instancing."""
    index = _node(tree, "GeometryNodeInputIndex", "Instance budget index")
    compare = _node(tree, "FunctionNodeCompare", "Enforce 20,000 instance budget")
    compare.data_type = "INT"
    compare.operation = "GREATER_EQUAL"
    # Blender 5.3.0 measured INT Compare identifiers are A/B; earlier RNA used
    # A_INT/B_INT. Keep the integer type check on either representation.
    a_id = "A" if any(socket.identifier == "A" for socket in compare.inputs) else "A_INT"
    b_id = "B" if any(socket.identifier == "B" for socket in compare.inputs) else "B_INT"
    _socket(compare.inputs, b_id, "NodeSocketInt", compare.bl_idname).default_value = MAX_INSTANCES
    delete = _node(tree, "GeometryNodeDeleteGeometry", "Cap generated points")
    delete.domain = "POINT"
    _link(tree, index, "Index", compare, a_id, "NodeSocketInt", "NodeSocketInt")
    _link(tree, compare, "Result", delete, "Selection")
    _link(tree, points_node, "Points", delete, "Geometry", "NodeSocketGeometry", "NodeSocketGeometry")
    return delete


def scatter_on_surface(base, instance_col, density, seed, align_normal):
    """Scatter a collection on a mesh, rejecting estimates above 20,000 instances.

    ``density`` is instances per surface area unit. The requested count is
    preflighted using polygon area; generated point indices are additionally
    trimmed to a hard 20,000 ceiling in the node tree. Returns a modifier.
    """
    _mesh(base, "base")
    if not hasattr(instance_col, "objects"):
        raise ValueError("instance_col must be an existing Blender Collection")
    density = _finite(density, "density", positive=True)
    seed = _int(seed, "seed", 0)
    if not isinstance(align_normal, bool):
        raise ValueError("align_normal must be bool")
    area = _area(base)
    if ceil(area * density) > MAX_INSTANCES:
        raise InstanceLimitError("scatter estimate exceeds the 20,000 instance limit")
    import bpy

    tree = modifier = None
    try:
        tree, modifier, group_in, group_out, geom_id, output_id = _start(bpy, base, "DSH Surface Scatter")
        col_id = _interface(tree, "Instance Collection", "INPUT", "NodeSocketCollection")
        density_id = _interface(tree, "Density", "INPUT", "NodeSocketFloat", density)
        seed_id = _interface(tree, "Seed", "INPUT", "NodeSocketInt", seed)
        _modifier_value(modifier, "Instance Collection", instance_col)
        _modifier_value(modifier, "Density", density)
        _modifier_value(modifier, "Seed", seed)
        distribute = _node(tree, "GeometryNodeDistributePointsOnFaces", "Distribute surface points")
        collection = _node(tree, "GeometryNodeCollectionInfo", "Instance collection")
        collection.transform_space = "ORIGINAL"
        instance = _node(tree, "GeometryNodeInstanceOnPoints", "Instance on surface")
        _link(tree, group_in, geom_id, distribute, "Mesh", "NodeSocketGeometry", "NodeSocketGeometry")
        _link(tree, group_in, density_id, distribute, "Density", "NodeSocketFloat", "NodeSocketFloat")
        _link(tree, group_in, seed_id, distribute, "Seed", "NodeSocketInt", "NodeSocketInt")
        _link(tree, group_in, col_id, collection, "Collection", "NodeSocketCollection", "NodeSocketCollection")
        for ident in ("Separate Children", "Reset Children"):
            optional = collection.inputs.get(ident)
            if optional is not None:
                optional.default_value = True
        capped = _cap_points(tree, distribute)
        _link(tree, capped, "Geometry", instance, "Points", "NodeSocketGeometry", "NodeSocketGeometry")
        _link(tree, collection, "Instances", instance, "Instance", "NodeSocketGeometry", "NodeSocketGeometry")
        if align_normal:
            _link(tree, distribute, "Rotation", instance, "Rotation")
        _finish(tree, group_out, output_id, instance, "Instances")
        return modifier
    except Exception:
        if tree is not None and modifier is not None:
            _rollback(bpy, base, tree, modifier)
        raise


def grid_array(obj, counts, spacings, center=True):
    """Create a 3D object array, limited to 20,000 instances.

    ``center=True`` (the backwards-compatible default) centers the array's
    instance origins on the source object's origin. Set ``center=False`` to
    anchor the first instance origin at that origin and grow toward positive
    X/Y/Z. Spacing must be finite on every axis; it must be positive only on
    axes with more than one instance, so a one-instance axis may use zero.

    The node tree keeps instances unrealized for efficient evaluation. Blender
    evaluated mesh/bounds queries can therefore report an empty or zero-sized
    mesh until instances are explicitly realized downstream.
    """
    _mesh(obj, "obj")
    if len(counts) != 3 or len(spacings) != 3:
        raise ValueError("counts and spacings must each contain three values")
    counts = tuple(_int(n, "counts") for n in counts)
    spacings = tuple(_finite(s, "spacings", positive=(counts[i] > 1))
                     for i, s in enumerate(spacings))
    if not isinstance(center, bool):
        raise ValueError("center must be bool")
    if counts[0] * counts[1] * counts[2] > MAX_INSTANCES:
        raise InstanceLimitError("grid array exceeds the 20,000 instance limit")
    import bpy

    tree = modifier = None
    try:
        tree, modifier, group_in, group_out, geom_id, output_id = _start(bpy, obj, "DSH Grid Array")
        grid = _node(tree, "GeometryNodeMeshGrid", "XY array points")
        values = (("Size X", max(counts[0] - 1, 0) * spacings[0], FLOAT_OR_DISTANCE_SOCKET_TYPES),
                  ("Size Y", max(counts[1] - 1, 0) * spacings[1], FLOAT_OR_DISTANCE_SOCKET_TYPES),
                  ("Vertices X", counts[0], "NodeSocketInt"),
                  ("Vertices Y", counts[1], "NodeSocketInt"))
        for ident, value, kind in values:
            _socket(grid.inputs, ident, kind, grid.bl_idname).default_value = value
        line = _node(tree, "GeometryNodeMeshLine", "Z array points")
        _socket(line.inputs, "Count", "NodeSocketInt", line.bl_idname).default_value = counts[2]
        _socket(line.inputs, "Start Location", owner=line.bl_idname).default_value = (
            0.0, 0.0, -(counts[2] - 1) * spacings[2] / 2.0 if center else 0.0)
        _socket(line.inputs, "Offset", owner=line.bl_idname).default_value = (
            0.0, 0.0, spacings[2] if counts[2] > 1 else 0.0)
        xy = _node(tree, "GeometryNodeInstanceOnPoints", "XY object array")
        xyz = _node(tree, "GeometryNodeInstanceOnPoints", "3D object array")
        xy_points = grid
        xy_output = "Mesh"
        if not center:
            transform = _node(tree, "GeometryNodeTransform", "Anchor XY array at origin")
            _socket(transform.inputs, "Translation", owner=transform.bl_idname).default_value = (
                max(counts[0] - 1, 0) * spacings[0] / 2.0,
                max(counts[1] - 1, 0) * spacings[1] / 2.0,
                0.0)
            _link(tree, grid, "Mesh", transform, "Geometry", "NodeSocketGeometry", "NodeSocketGeometry")
            xy_points = transform
            xy_output = "Geometry"
        _link(tree, xy_points, xy_output, xy, "Points", "NodeSocketGeometry", "NodeSocketGeometry")
        _link(tree, group_in, geom_id, xy, "Instance", "NodeSocketGeometry", "NodeSocketGeometry")
        _link(tree, line, "Mesh", xyz, "Points", "NodeSocketGeometry", "NodeSocketGeometry")
        _link(tree, xy, "Instances", xyz, "Instance", "NodeSocketGeometry", "NodeSocketGeometry")
        _finish(tree, group_out, output_id, xyz, "Instances")
        return modifier
    except Exception:
        if tree is not None and modifier is not None:
            _rollback(bpy, obj, tree, modifier)
        raise


def curve_array(curve_obj, instance_obj, count):
    """Evenly instance an object along a curve, limited to 20,000 points."""
    if getattr(curve_obj, "type", None) != "CURVE":
        raise ValueError("curve_obj must be a curve object")
    if getattr(instance_obj, "type", None) not in {"MESH", "CURVE", "FONT", "SURFACE", "EMPTY"}:
        raise ValueError("instance_obj must be a Blender object suitable for instancing")
    count = _int(count, "count")
    if count > MAX_INSTANCES:
        raise InstanceLimitError("curve array exceeds the 20,000 instance limit")
    import bpy

    tree = modifier = None
    try:
        tree, modifier, group_in, group_out, geom_id, output_id = _start(bpy, curve_obj, "DSH Curve Array")
        object_id = _interface(tree, "Instance Object", "INPUT", "NodeSocketObject")
        _modifier_value(modifier, "Instance Object", instance_obj)
        info = _node(tree, "GeometryNodeObjectInfo", "Array source object")
        info.transform_space = "ORIGINAL"
        if info.inputs.get("As Instance") is not None:
            info.inputs["As Instance"].default_value = True
        resample = _node(tree, "GeometryNodeResampleCurve", "Evenly spaced curve points")
        # Blender 5.3.0 measured Menu enum: Evaluated / Count / Length.
        # Earlier versions expose the same choice as the node's mode property.
        mode_socket = resample.inputs.get("Mode")
        if mode_socket is not None:
            _socket(resample.inputs, "Mode", "NodeSocketMenu", resample.bl_idname).default_value = "Count"
        else:
            resample.mode = "COUNT"
        _socket(resample.inputs, "Count", "NodeSocketInt", resample.bl_idname).default_value = count
        to_points = _node(tree, "GeometryNodeCurveToPoints", "Curve points and orientation")
        to_points.mode = "EVALUATED"
        instance = _node(tree, "GeometryNodeInstanceOnPoints", "Instance along curve")
        _link(tree, group_in, geom_id, resample, "Curve", "NodeSocketGeometry", "NodeSocketGeometry")
        _link(tree, resample, "Curve", to_points, "Curve", "NodeSocketGeometry", "NodeSocketGeometry")
        _link(tree, to_points, "Points", instance, "Points", "NodeSocketGeometry", "NodeSocketGeometry")
        _link(tree, group_in, object_id, info, "Object", "NodeSocketObject", "NodeSocketObject")
        _link(tree, info, "Geometry", instance, "Instance", "NodeSocketGeometry", "NodeSocketGeometry")
        _link(tree, to_points, "Rotation", instance, "Rotation")
        _finish(tree, group_out, output_id, instance, "Instances")
        return modifier
    except Exception:
        if tree is not None and modifier is not None:
            _rollback(bpy, curve_obj, tree, modifier)
        raise
