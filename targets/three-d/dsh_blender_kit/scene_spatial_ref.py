"""Camera, depth and anchor continuation with Blender-native camera axes.

All distances obey ``world_metres = source_distance * scale_factor``. The
library never interprets scale_note. If confirmed MoGe output is 0.52 times
truth, pass 1/0.52; if output is 1/0.52 times truth, pass 0.52. For example,
a principal-point depth of 10 becomes camera-local (0, 0, -5.2) at factor
0.52, versus (0, 0, -10) at 1.0. Camera translation and anchor dimensions use
the same multiplier. Camera local -Z is forward and +Y is up.

Private numerical helpers work without Blender. bpy imports are deferred.
"""

from math import atan, atan2, cos, degrees, isfinite, pi, sin

import numpy as np

__all__ = [
    "apply_intrinsics_to_camera", "build_ground_from_depth",
    "build_anchor_proxy_boxes",
]


def _positive(value, label):
    if isinstance(value, (bool, np.bool_)):
        raise ValueError(label + " must be finite and positive")
    try:
        value = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(label + " must be finite and positive") from exc
    if not isfinite(value) or value <= 0:
        raise ValueError(label + " must be finite and positive")
    return value


def _vector(value, label):
    try:
        result = np.asarray(value, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError(label + " must contain three finite coordinates") from exc
    if result.shape != (3,) or not np.isfinite(result).all():
        raise ValueError(label + " must contain three finite coordinates")
    return result


def _intrinsics(value):
    try:
        matrix = np.asarray(value, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError("intrinsics_norm must be a finite normalized 3x3 matrix") from exc
    if matrix.shape != (3, 3) or not np.isfinite(matrix).all():
        raise ValueError("intrinsics_norm must be a finite normalized 3x3 matrix")
    if (matrix[0, 0] <= 0 or matrix[1, 1] <= 0 or
            not np.allclose(matrix[2], (0, 0, 1), rtol=0, atol=1e-12) or
            abs(matrix[0, 1]) > 1e-12 or abs(matrix[1, 0]) > 1e-12):
        raise ValueError("intrinsics_norm requires positive focal lengths, zero skew and bottom row [0,0,1]")
    return matrix


def _integer(value, label):
    number = _positive(value, label)
    if number != int(number):
        raise ValueError(label + " must be a positive integer")
    return int(number)


def _camera_parameters(intrinsics_norm, width, height):
    """Pure Blender HORIZONTAL-fit calibration, including non-square pixels.

    fx_pixels = fx_norm * width, lens_mm = fx_norm * sensor_width_mm.
    Blender fy_pixels = fx_pixels / (pixel_aspect_y / pixel_aspect_x).
    Principal-point shifts use Blender's horizontal view factor, width.
    """
    k = _intrinsics(intrinsics_norm)
    width, height = _integer(width, "width"), _integer(height, "height")
    fx, fy, cx, cy = k[0, 0], k[1, 1], k[0, 2], k[1, 2]
    pixel_ratio = float(fx * width / (fy * height))
    if not 1 / 200 <= pixel_ratio <= 200:
        raise ValueError("intrinsics require a pixel aspect outside Blender's [1/200,200] range")
    sensor_width = 36.0
    return {
        "width": width, "height": height, "intrinsicsNorm": k.tolist(),
        "lens": float(fx * sensor_width), "sensorWidth": sensor_width,
        "sensorHeight": float(sensor_width * fx / fy), "sensorFit": "HORIZONTAL",
        "aspectRatio": float(width / height),
        "fovXDeg": degrees(2 * atan(0.5 / fx)),
        "fovYDeg": degrees(2 * atan(0.5 / fy)),
        "pixelAspectX": max(1.0, 1.0 / pixel_ratio),
        "pixelAspectY": max(1.0, pixel_ratio),
        "shiftX": float(0.5 - cx), "shiftY": float((cy - 0.5) * fx / fy),
    }


def _rotation_matrix(rotation):
    """Blender XYZ Euler: Rz @ Ry @ Rx, acting on column vectors."""
    x, y, z = _vector(rotation, "rotation")
    cx, sx, cy, sy, cz, sz = cos(x), sin(x), cos(y), sin(y), cos(z), sin(z)
    return np.array([
        [cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx],
        [sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx],
        [-sy, cy * sx, cy * cx],
    ])


def _backproject_depth(depth, intrinsics_norm, scale_factor=1.0, patch_size=16):
    """Pixel-centre sampling into Blender CAMERA LOCAL coordinates (x,-y,-z).

    A pixel (u,v) is ((u+.5)/width,(v+.5)/height); depth measures optical-axis
    distance, not ray length. Invalid/nonpositive depths are excluded.
    """
    k = _intrinsics(intrinsics_norm)
    scale = _positive(scale_factor, "scale_factor")
    stride = _integer(patch_size, "patch_size")
    try:
        image = np.asarray(depth, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError("depth must be a nonempty two-dimensional array") from exc
    if image.ndim != 2 or not image.size:
        raise ValueError("depth must be a nonempty two-dimensional array")
    height, width = image.shape
    rows, cols = np.meshgrid(np.arange(0, height, stride), np.arange(0, width, stride), indexing="ij")
    sampled = image[rows, cols]
    valid = np.isfinite(sampled) & (sampled > 0)
    if np.count_nonzero(valid) < 3:
        raise ValueError("depth must provide at least three valid positive samples")
    z = sampled[valid] * scale
    x = ((cols[valid] + 0.5) / width - k[0, 2]) * z / k[0, 0]
    y = -((rows[valid] + 0.5) / height - k[1, 2]) * z / k[1, 1]
    return np.column_stack((x, y, -z))


def _fit_plane(points, tolerance):
    """Deterministic RANSAC followed by orthogonal least-squares refinement.

    A supported upward ground candidate (>=15% consensus, |normal.z|>=.65)
    takes priority over a wall. Otherwise the dominant plane is returned and
    the caller warns that it may not be ground. Search uses <=4096 samples;
    final consensus, point count and residual use all supplied samples.
    """
    points = np.asarray(points, dtype=float)
    if points.ndim != 2 or points.shape[1:] != (3,) or len(points) < 3 or not np.isfinite(points).all():
        raise ValueError("plane fitting requires at least three finite 3D points")
    tolerance = _positive(tolerance, "tolerance")

    def least_squares(values):
        origin = values.mean(axis=0)
        _, singular, vectors = np.linalg.svd(values - origin, full_matrices=False)
        if len(singular) < 2 or singular[1] <= max(singular[0] * 1e-10, 1e-12):
            raise ValueError("depth samples are collinear; no plane can be fitted")
        normal = vectors[-1]
        sign_axis = 2 if abs(normal[2]) > 1e-10 else int(np.argmax(np.abs(normal)))
        if normal[sign_axis] < 0:
            normal = -normal
        return origin, normal

    search = points[np.linspace(0, len(points) - 1, min(len(points), 4096), dtype=int)]
    origin, normal = least_squares(search)
    candidates = [(origin, normal)]
    random = np.random.default_rng(0)
    for _ in range(192):
        a, b, c = search[random.choice(len(search), 3, replace=False)]
        normal = np.cross(b - a, c - a)
        norm = np.linalg.norm(normal)
        if norm > 1e-12:
            candidates.append((a, normal / norm))
    best, ground = None, None
    for origin, normal in candidates:
        count = int(np.count_nonzero(np.abs((search - origin) @ normal) <= tolerance))
        item = (count, origin, normal)
        if best is None or count > best[0]:
            best = item
        if abs(normal[2]) >= 0.65 and count >= max(3, int(np.ceil(len(search) * 0.15))):
            if ground is None or count > ground[0]:
                ground = item
    _, origin, normal = ground if ground is not None else best
    mask = np.abs((points - origin) @ normal) <= tolerance
    for _ in range(3):
        origin, normal = least_squares(points[mask])
        updated = np.abs((points - origin) @ normal) <= tolerance
        if np.array_equal(mask, updated):
            break
        mask = updated
    # Refit the returned consensus so diagnostics and mesh share one plane.
    origin, normal = least_squares(points[mask])
    residual = (points[mask] - origin) @ normal
    return {"origin": origin, "normal": normal, "inliers": mask,
            "inlierRatio": float(mask.mean()),
            "reprojectionRmsM": float(np.sqrt(np.mean(residual ** 2)))}


def _box_record(anchor, index, scale_factor, prefix):
    if not isinstance(anchor, dict) or "center" not in anchor or "size" not in anchor:
        raise ValueError("each anchor requires center and size three-vectors")
    center = _vector(anchor["center"], "anchor center") * scale_factor
    size = _vector(anchor["size"], "anchor size") * scale_factor
    if np.any(size <= 0):
        raise ValueError("anchor size components must be positive")
    rotation = _vector(anchor.get("rotation", (0, 0, 0)), "anchor rotation")
    name = anchor.get("name", prefix + str(index + 1))
    if not isinstance(name, str) or not name.strip():
        raise ValueError("anchor name must be a nonempty string")
    corners = np.array([(x, y, z) for x in (-0.5, 0.5)
                        for y in (-0.5, 0.5) for z in (-0.5, 0.5)]) * size
    corners = corners @ _rotation_matrix(rotation).T + center
    low, high = corners.min(axis=0), corners.max(axis=0)
    return {"name": name, "center": center.tolist(), "size": size.tolist(),
            "rotation": rotation.tolist(), "bboxWorld": {
                "min": low.tolist(), "max": high.tolist(),
                "center": ((low + high) / 2).tolist(), "dimensions": (high - low).tolist()},
            "anchorSource": anchor.get("source", "anchors")}


def apply_intrinsics_to_camera(intrinsics_norm, *, width=None, height=None, camera=None, position=None, rotation=None, scale_factor=1.0, name="SpatialRefCamera"):
    """Create/update a perspective camera using normalized 3x3 intrinsics.

    Required return keys: camera (live Object), width, height, intrinsicsNorm,
    scaleFactor, warnings. Diagnostic keys: cameraName, lens (mm), sensorWidth,
    sensorHeight, sensorFit, aspectRatio (pixel width/height), fovXDeg/fovYDeg
    (centred sensor apertures), position, rotationEuler, pixelAspectX/Y, shiftX/Y.

    Omitted dimensions use scene render dimensions. HORIZONTAL sensor fit uses
    a 36mm sensor width and lens=fx_norm*36; non-square focal pixels are matched
    through scene pixel aspect, and off-centre principal points through shifts.
    Sets render resolution percentage to 100. Supplied camera must be CAMERA.
    New-camera default source position=(0,6,3), XYZ Euler=(atan2(6,3),0,pi):
    local -Z points at origin from +Y; local +Y points upward. At factor 1,
    principal-point depth sqrt(45) = 6.7082039325 maps to world (0,0,0).
    On update, omitted pose components preserve the existing WORLD pose
    (without re-scaling it).
    Explicit position is multiplied by scale_factor; rotation is XYZ radians.
    Distances multiply, never divide: 0.52 shrinks by 48%; a confirmed MoGe
    output/truth ratio 0.52 requires 1/0.52, while ratio 1/0.52 requires 0.52.
    Callers must choose using scale_note; no automatic scale inference occurs.
    """
    k = _intrinsics(intrinsics_norm)
    scale = _positive(scale_factor, "scale_factor")
    supplied_position = None if position is None else _vector(position, "position") * scale
    supplied_rotation = None if rotation is None else _vector(rotation, "rotation")
    if width is not None:
        _integer(width, "width")
    if height is not None:
        _integer(height, "height")
    if camera is not None and getattr(camera, "type", None) != "CAMERA":
        raise ValueError("camera must be a Blender CAMERA object")
    import bpy

    scene = bpy.context.scene
    bpy.context.view_layer.update()
    params = _camera_parameters(k, scene.render.resolution_x if width is None else width,
                                scene.render.resolution_y if height is None else height)
    warnings = []
    if not np.isclose(params["pixelAspectX"], params["pixelAspectY"]):
        warnings.append("Non-square focal pixels require the returned scene pixel aspect ratio.")
    if camera is None:
        camera = bpy.data.objects.new(name, bpy.data.cameras.new(name))
        bpy.context.collection.objects.link(camera)
        current_position = np.array((0.0, 6.0, 3.0)) * scale
        current_rotation = np.array((atan2(6, 3), 0.0, pi))
    else:
        current_position = np.array(tuple(camera.matrix_world.translation), dtype=float)
        current_rotation = np.array(tuple(camera.matrix_world.to_euler("XYZ")), dtype=float)
    position = current_position if supplied_position is None else supplied_position
    rotation = current_rotation if supplied_rotation is None else supplied_rotation
    transform = np.eye(4)
    transform[:3, :3] = _rotation_matrix(rotation)
    transform[:3, 3] = position
    camera.rotation_mode = "XYZ"
    camera.matrix_world = transform.tolist()
    data = camera.data
    data.type = "PERSP"
    data.sensor_fit = params["sensorFit"]
    data.sensor_width, data.sensor_height = params["sensorWidth"], params["sensorHeight"]
    data.lens, data.shift_x, data.shift_y = params["lens"], params["shiftX"], params["shiftY"]
    scene.render.resolution_x, scene.render.resolution_y = params["width"], params["height"]
    scene.render.resolution_percentage = 100
    scene.render.pixel_aspect_x, scene.render.pixel_aspect_y = params["pixelAspectX"], params["pixelAspectY"]
    scene.camera = camera
    bpy.context.view_layer.update()
    return dict(params, camera=camera, cameraName=camera.name, position=position.tolist(),
                rotationEuler=rotation.tolist(), scaleFactor=scale, warnings=warnings)


def build_ground_from_depth(depth, *, intrinsics_norm, scale_factor=1.0, patch_size=16, name="GroundPlane"):
    """Build an editable plane from pixel-stride depth samples and ACTIVE camera.

    Required return keys: object (live Object), sampledPoints (valid samples),
    scaleFactor, warnings. Diagnostics: objectName, planeOrigin, planeNormal,
    heightM (plane Z at world X=Y=0; for vertical planes origin Z), inlierRatio,
    pointCount, reprojectionRmsM (orthogonal inlier fit RMS, metres, NOT pixels),
    sampledWorldPoints (first <=64 valid samples in row-major order from the
    patch_size row/column stride grid starting at pixel (0,0), including outliers).

    Depth is camera-forward axial distance, not ray length. Backprojection uses
    normalized pixel centres, camera local -Z forward/+Y up and the active
    camera's world translation and rotation. Camera scale is ignored, as in
    Blender projection. No active perspective camera raises ValueError.
    Deterministic RANSAC favours supported upward surfaces, then fits consensus
    by SVD. A steep dominant plane is returned with an explicit warning.
    scale_factor multiplies depth, not the already-world-metric camera pose.
    See module scale_note guidance: confirmed output/truth .52 => factor 1/.52;
    confirmed output/truth 1/.52 => factor .52; no automatic inference occurs.
    """
    points = _backproject_depth(depth, intrinsics_norm, scale_factor, patch_size)
    scale = _positive(scale_factor, "scale_factor")
    import bpy
    from .geo import _mesh_object

    bpy.context.view_layer.update()
    camera = bpy.context.scene.camera
    if camera is None or camera.type != "CAMERA" or camera.data.type != "PERSP":
        raise ValueError("ground reconstruction requires an active perspective scene camera; "
                         "no active scene camera: create or assign a perspective camera first")
    world = np.asarray(camera.matrix_world, dtype=float)
    if world.shape != (4, 4) or not np.isfinite(world).all():
        raise ValueError("active camera has an invalid world matrix")
    u, singular, vt = np.linalg.svd(world[:3, :3])
    if np.min(singular) <= 1e-12 or np.linalg.det(u @ vt) < 0:
        raise ValueError("active camera world pose must be nonsingular and right-handed")
    rigid_rotation = u @ vt
    points = points @ rigid_rotation.T + world[:3, 3]
    tolerance = max(0.01 * scale, 0.005 * float(np.median(np.linalg.norm(points - world[:3, 3], axis=1))))
    fit = _fit_plane(points, tolerance)
    origin, normal, mask = fit["origin"], fit["normal"], fit["inliers"]
    warnings = []
    if not np.allclose(singular, 1):
        warnings.append("Camera object scale ignored; only world rotation and translation used.")
    if abs(normal[2]) < 0.65:
        warnings.append("Dominant reference plane is steep and may be a wall, not ground.")
    if fit["inlierRatio"] < 0.5:
        warnings.append("Plane consensus covers less than half the valid depth samples.")
    axis = np.eye(3)[int(np.argmin(np.abs(normal)))]
    tangent = np.cross(axis, normal)
    tangent /= np.linalg.norm(tangent)
    bitangent = np.cross(normal, tangent)
    projected = np.column_stack(((points[mask] - origin) @ tangent, (points[mask] - origin) @ bitangent))
    low, high = projected.min(axis=0), projected.max(axis=0)
    vertices = [tangent * x + bitangent * y for x, y in
                ((low[0], low[1]), (high[0], low[1]), (high[0], high[1]), (low[0], high[1]))]
    obj = _mesh_object(name, [v.tolist() for v in vertices], [(0, 1, 2, 3)], location=origin.tolist())
    height = float(np.dot(origin, normal) / normal[2]) if abs(normal[2]) > 1e-8 else float(origin[2])
    if abs(normal[2]) <= 1e-8:
        warnings.append("Vertical plane has no floor height; heightM is planeOrigin Z.")
    return {"object": obj, "objectName": obj.name, "sampledPoints": len(points),
            "scaleFactor": scale, "warnings": warnings, "planeOrigin": origin.tolist(),
            "planeNormal": normal.tolist(), "heightM": height,
            "inlierRatio": fit["inlierRatio"], "pointCount": len(points),
            "reprojectionRmsM": fit["reprojectionRmsM"], "sampledWorldPoints": points[:64].tolist()}


def build_anchor_proxy_boxes(anchors, *, scale_factor=1.0, collection=None, prefix="Anchor"):
    """Create editable, baked-size native mesh boxes for ordered world anchors.

    anchors is a sequence of {center, size, name?, rotation?}; an anchors_json
    wrapper {anchors: [...]} is also accepted. Center/size are source-world
    three-vectors, size components must be positive. Rotation is Blender XYZ
    Euler radians. No camera transform is applied to these world coordinates.
    scale_factor multiplies center and size; explicit .52 shrinks both by 48%.
    A confirmed MoGe output/truth .52 needs 1/.52 instead; scale_note is never
    parsed or applied automatically. collection is a Blender Collection object
    or its existing name; omitted collection uses the active layer collection.

    Required return keys: objects (live Objects), anchors, scaleFactor, warnings.
    Each anchors record retains name/center/size/rotation. Diagnostics: each
    record's bboxWorld {min,max,center,dimensions} encloses all eight rotated
    world corners; anchorSource records the source hint. Top-level boxNames,
    boxCount, anchorSource identify the produced set and input envelope.
    """
    scale = _positive(scale_factor, "scale_factor")
    source = "anchors_json" if isinstance(anchors, dict) else "anchors"
    if isinstance(anchors, dict):
        if "anchors" not in anchors:
            raise ValueError("anchors_json requires an anchors sequence")
        anchors = anchors["anchors"]
    if isinstance(anchors, (str, bytes, dict)):
        raise ValueError("anchors must be a sequence of anchor dictionaries")
    try:
        records = [_box_record(anchor, i, scale, prefix) for i, anchor in enumerate(anchors)]
    except TypeError as exc:
        raise ValueError("anchors must be a sequence of anchor dictionaries") from exc
    import bpy
    from .geo import make_box

    if isinstance(collection, str):
        collection = bpy.data.collections.get(collection)
        if collection is None:
            raise ValueError("collection name does not identify an existing Blender collection")
    if collection is not None and not hasattr(getattr(collection, "objects", None), "link"):
        raise ValueError("collection must be a Blender Collection")
    objects = []
    for record in records:
        obj = make_box(record["size"], name=record["name"], location=record["center"], collection=collection)
        obj.rotation_mode = "XYZ"
        obj.rotation_euler = record["rotation"]
        record["name"] = obj.name
        objects.append(obj)
    bpy.context.view_layer.update()
    return {"objects": objects, "anchors": records, "scaleFactor": scale, "warnings": [],
            "boxNames": [obj.name for obj in objects], "boxCount": len(objects), "anchorSource": source}
