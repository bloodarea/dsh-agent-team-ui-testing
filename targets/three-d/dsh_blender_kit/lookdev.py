"""Deterministic world-bounds camera framing and scale-aware three-point light.

No Blender dependency is imported until a public mutating recipe is called.
Fill means the larger of the projected world-AABB width/frame-width and
height/frame-height, not foreground pixel area. Sparse/rounded silhouettes may
occupy less than their AABB. Non-default fill_ratio explicitly overrides 65%.
"""

from itertools import product
from math import atan2, cos, degrees, isfinite, radians, sin, sqrt

from ._context import objects_list, positive
from .qa import _bounds, world_bbox


def _finite(value, name):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(name + " must be finite") from exc
    if not isfinite(result):
        raise ValueError(name + " must be finite")
    return result


def _positive(value, name, *, zero=False):
    return positive(_finite(value, name), name, zero=zero)


def _targets(targets):
    try:
        result = objects_list(targets)
    except TypeError as exc:
        raise ValueError("targets must contain at least one bounded object") from exc
    if not result:
        raise ValueError("targets must contain at least one bounded object")
    return result


def _target_bounds(targets):
    import bpy

    bpy.context.view_layer.update()
    boxes = [world_bbox(obj) for obj in targets]
    result = _bounds(point for box in boxes for point in (box["min"], box["max"]))
    if max(result["dimensions"]) <= 0:
        raise ValueError("targets must have a positive world-bbox span")
    return result


def _direction(azimuth_deg, elevation_deg):
    azimuth, elevation = radians(azimuth_deg), radians(elevation_deg)
    return (cos(elevation) * cos(azimuth), cos(elevation) * sin(azimuth), sin(elevation))


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _camera_fit(bounds, *, azimuth_deg=35.0, elevation_deg=22.0,
                fill_ratio=0.65, lens=50.0, aspect=1.0):
    """Pure perspective solver: sphere upper bound, exact AABB projection fit.

    Camera has a 36 mm horizontal sensor, zero shift, local -Z forward/+Y up.
    Sphere tangent projection r/sqrt(d*d-r*r) brackets the fit; bisection
    solves max(projected width, projected height) == fill_ratio. All lengths
    scale linearly, including clipping planes in frame_camera.
    """
    azimuth_deg = _finite(azimuth_deg, "azimuth_deg")
    elevation_deg = _finite(elevation_deg, "elevation_deg")
    if not -90 <= elevation_deg <= 90:
        raise ValueError("elevation_deg must be in [-90, 90]")
    fill_ratio = _finite(fill_ratio, "fill_ratio")
    if not 0.3 <= fill_ratio <= 0.9:
        raise ValueError("fill_ratio must be in [0.3, 0.9]")
    lens, aspect = _positive(lens, "lens"), _positive(aspect, "aspect")
    low, high = bounds["min"], bounds["max"]
    box = _bounds(product(*zip(low, high)))
    if any(a > b for a, b in zip(low, high)):
        raise ValueError("bounds min must be <= max")
    center = box["center"]
    radius = sqrt(sum((size / 2) ** 2 for size in box["dimensions"]))
    if radius <= 0:
        raise ValueError("targets must have a positive world-bbox span")
    outward = _direction(azimuth_deg, elevation_deg)
    azimuth, elevation = radians(azimuth_deg), radians(elevation_deg)
    right = (-sin(azimuth), cos(azimuth), 0.0)
    up = (-sin(elevation) * cos(azimuth), -sin(elevation) * sin(azimuth), cos(elevation))
    corners = [tuple(v - c for v, c in zip(point, center))
               for point in product(*zip(low, high))]
    projected = [(_dot(point, right), _dot(point, up), _dot(point, outward)) for point in corners]
    tan_x = 18.0 / lens
    tan_y = tan_x / aspect

    def extents(distance):
        xs = [x / ((distance - z) * tan_x) for x, y, z in projected]
        ys = [y / ((distance - z) * tan_y) for x, y, z in projected]
        return ((max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2)

    lower = max(z for x, y, z in projected) + radius * 1e-12
    upper = radius * sqrt(1 + 1 / (fill_ratio * min(tan_x, tan_y)) ** 2)
    for _ in range(80):
        middle = (lower + upper) / 2
        if max(extents(middle)) > fill_ratio:
            lower = middle
        else:
            upper = middle
    distance = upper
    return {"center": center, "radius": radius, "distance": distance,
            "location": [c + distance * v for c, v in zip(center, outward)],
            "forward": [-v for v in outward], "right": list(right), "up": list(up),
            "projectedFill": list(extents(distance))}


def frame_camera(targets, *, azimuth_deg=35.0, elevation_deg=22.0, fill_ratio=0.65, lens=50.0, name='LookdevCamera'):
    """Fit target union world-AABB and return the active native camera.

    Default max normalized AABB span is 65%; fill_ratio accepts [0.3, 0.9].
    Existing same-named cameras are reused. A different object type is rejected.
    The camera uses a deterministic horizontal 36 mm sensor and zero shift.
    Live VIEW_3D regions are aligned to the camera; headless scenes work too.
    """
    targets = _targets(targets)
    # Validate before importing Blender or changing any scene state.
    _camera_fit({"min": [-1, -1, -1], "max": [1, 1, 1]}, azimuth_deg=azimuth_deg,
                elevation_deg=elevation_deg, fill_ratio=fill_ratio, lens=lens)
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be a non-empty string")
    import bpy
    from mathutils import Vector

    scene = bpy.context.scene
    render = scene.render
    aspect = (render.resolution_x * render.pixel_aspect_x /
              (render.resolution_y * render.pixel_aspect_y))
    fit = _camera_fit(_target_bounds(targets), azimuth_deg=azimuth_deg,
                      elevation_deg=elevation_deg, fill_ratio=fill_ratio, lens=lens, aspect=aspect)
    camera = bpy.data.objects.get(name)
    if camera is not None and camera.type != "CAMERA":
        raise ValueError("name must identify a CAMERA or an unused object name")
    if camera is None:
        camera = bpy.data.objects.new(name, bpy.data.cameras.new(name + "Data"))
        scene.collection.objects.link(camera)
    camera.data.type = "PERSP"
    camera.data.lens = float(lens)
    camera.data.sensor_fit = "HORIZONTAL"
    camera.data.sensor_width = 36.0
    camera.data.shift_x = camera.data.shift_y = 0.0
    camera.location = fit["location"]
    camera.rotation_euler = Vector(fit["forward"]).to_track_quat('-Z', 'Y').to_euler()
    camera.data.clip_start = max(fit["radius"] * 1e-4, 1e-6)
    camera.data.clip_end = max(fit["distance"] + fit["radius"] * 4, camera.data.clip_start * 100)
    scene.camera = camera
    bpy.context.view_layer.update()
    screen = getattr(bpy.context, "screen", None)
    if screen is not None:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                space = area.spaces.active
                space.camera = camera
                space.region_3d.view_perspective = 'CAMERA'
    return camera


def clean_world_bg(color=(0.14, 0.14, 0.16), strength=0.6):
    """Set a clean RGB world background (linear [0,1]); return native World."""
    try:
        color = tuple(_finite(v, "color") for v in color)
    except TypeError as exc:
        raise ValueError("color must contain 3 finite RGB components in [0, 1]") from exc
    if len(color) != 3 or any(v < 0 or v > 1 for v in color):
        raise ValueError("color must contain 3 finite RGB components in [0, 1]")
    strength = _positive(strength, "strength", zero=True)
    import bpy

    world = bpy.data.worlds.get("V7LookdevWorld")
    if world is None:
        world = bpy.data.worlds.new("V7LookdevWorld")
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    background = next((node for node in nodes if node.type == 'BACKGROUND'), None)
    output = next((node for node in nodes if node.type == 'OUTPUT_WORLD' and node.is_active_output), None)
    if background is None:
        background = nodes.new('ShaderNodeBackground')
    if output is None:
        output = nodes.new('ShaderNodeOutputWorld')
    background.inputs['Color'].default_value = (*color, 1.0)
    background.inputs['Strength'].default_value = strength
    links.new(background.outputs['Background'], output.inputs['Surface'])
    bpy.context.scene.world = world
    return world


def setup_lighting(targets, *, mood='studio', key_energy=None, environment_strength=0.6):
    """Return Key/Fill/Rim AREA objects; distances and sizes scale with bounds.

    Default energy scales with span squared, preserving irradiance across
    scales. Explicit key_energy is watts and is not rescaled. Key is 40 degrees
    off the camera azimuth and elevated 35 degrees, at 2.8 subject spans.
    The three named rig lights are reused; unrelated lights are untouched.
    """
    targets = _targets(targets)
    if mood not in ('studio', 'warm', 'dramatic'):
        raise ValueError("mood must be one of {'studio', 'warm', 'dramatic'}")
    if key_energy is not None:
        key_energy = _positive(key_energy, "key_energy")
    environment_strength = _positive(environment_strength, "environment_strength", zero=True)
    import bpy
    from mathutils import Vector

    bounds = _target_bounds(targets)
    center, span = bounds["center"], max(bounds["dimensions"])
    camera = bpy.context.scene.camera
    azimuth = 35.0
    if camera is not None:
        delta = [v - c for v, c in zip(camera.matrix_world.translation, center)]
        if delta[0] or delta[1]:
            azimuth = degrees(atan2(delta[1], delta[0]))
    ratios = {'studio': (1.0, 0.45, 0.7), 'warm': (1.0, 0.35, 0.6), 'dramatic': (1.0, 0.12, 1.0)}[mood]
    colors = {'studio': ((1.0, 0.95, 0.9), (0.82, 0.9, 1.0), (1.0, 1.0, 1.0)),
              'warm': ((1.0, 0.73, 0.48), (0.65, 0.8, 1.0), (1.0, 0.88, 0.65)),
              'dramatic': ((1.0, 0.88, 0.74), (0.55, 0.7, 1.0), (0.78, 0.87, 1.0))}[mood]
    rig = (('Key', 40, 35, 2.8, 0.8), ('Fill', -50, 25, 3.0, 1.25), ('Rim', 155, 50, 2.5, 0.65))
    # Preflight all names before creating a partial light rig.
    for role, offset, elevation, distance, size in rig:
        existing = bpy.data.objects.get('V7Lookdev-' + role)
        if existing is not None and existing.type != 'LIGHT':
            raise ValueError("targets lighting name V7Lookdev-" + role + " must identify a LIGHT")
    energy = 500.0 * span * span if key_energy is None else key_energy
    result = {}
    for (role, offset, elevation, distance, size), ratio, color in zip(rig, ratios, colors):
        name = 'V7Lookdev-' + role
        light = bpy.data.objects.get(name)
        if light is None:
            light = bpy.data.objects.new(name, bpy.data.lights.new(name + 'Data', 'AREA'))
            bpy.context.scene.collection.objects.link(light)
        light.data.type = 'AREA'
        light.data.shape = 'DISK'
        light.data.size = span * size
        light.data.energy = energy * ratio
        light.data.color = color
        direction = _direction(azimuth + offset, elevation)
        light.location = [c + distance * span * v for c, v in zip(center, direction)]
        light.rotation_euler = (Vector(center) - light.location).to_track_quat('-Z', 'Y').to_euler()
        result[role.lower()] = light
    clean_world_bg(strength=environment_strength)
    bpy.context.view_layer.update()
    return result
