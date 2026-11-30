"""Editable Z-up humanoid T-pose blockouts and anchor-driven deform rigs.

Characters face -Y; left is +X. Blockout returns a root Empty whose mesh and
anchor children remain separate/editable. Anchor names use Blender .L/.R
suffixes and are stored in each Empty's ``kit.anchor`` custom property.
"""

from math import cos, sin, pi, sqrt, isfinite, exp

from . import geo
from ._context import positive, count, objects_list, object_context


def _anchor_positions(height, proportions=None):
    """Pure coordinate recipe; all proportions except heads are fractions of H."""
    height = positive(height, "height")
    p = {"heads": 7.5, "shoulder_width": 0.25, "hip_width": 0.18,
         "torso_depth": 0.14, "arm_length": 0.34, "leg_length": 0.52}
    supplied = dict(proportions or {})
    unknown = set(supplied) - set(p)
    if unknown:
        raise ValueError("Unknown proportions: " + ", ".join(sorted(unknown)))
    p.update(supplied)
    p = {key: positive(value, key) for key, value in p.items()}
    if not 4 <= p["heads"] <= 12:
        raise ValueError("heads must be between 4 and 12")
    if any(p[key] >= 0.9 for key in p if key != "heads"):
        raise ValueError("Body proportions must be fractions smaller than 0.9")
    head_height = height / p["heads"]
    neck = height - head_height * 1.15
    shoulder = neck - height * 0.035
    pelvis = height * p["leg_length"]
    ankle = height * 0.06
    if pelvis >= shoulder - 0.1 * height or pelvis <= ankle + 0.15 * height:
        raise ValueError("leg_length leaves no valid torso or legs")
    chest = pelvis + (shoulder - pelvis) * 0.72
    spine = pelvis + (chest - pelvis) * 0.45
    anchors = {"pelvis": (0, 0, pelvis), "spine": (0, 0, spine),
               "chest": (0, 0, chest), "neck": (0, 0, neck),
               "head": (0, 0, height - head_height / 2), "head_tip": (0, 0, height)}
    half_shoulder, half_hip = height * p["shoulder_width"] / 2, height * p["hip_width"] / 2
    for side, sign in (("L", 1), ("R", -1)):
        arm = height * p["arm_length"]
        points = {
            "shoulder": (sign * half_shoulder, 0, shoulder),
            "elbow": (sign * (half_shoulder + arm * 0.52), 0, shoulder),
            "wrist": (sign * (half_shoulder + arm), 0, shoulder),
            "hand": (sign * (half_shoulder + arm + height * 0.055), 0, shoulder),
            "hip": (sign * half_hip * 0.68, 0, pelvis),
            "knee": (sign * half_hip * 0.68, -height * 0.008, ankle + (pelvis - ankle) * 0.48),
            "ankle": (sign * half_hip * 0.68, 0, ankle),
            "toe": (sign * half_hip * 0.68, -height * 0.11, height * 0.03),
        }
        anchors.update({key + "." + side: value for key, value in points.items()})
    return anchors, p


def _segment(start, end, radius, name, collection):
    from mathutils import Vector

    start, end = Vector(start), Vector(end)
    delta = end - start
    obj = geo.make_cylinder(radius, delta.length, 16, name=name,
                            location=(start + end) / 2, collection=collection)
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = Vector((0, 0, 1)).rotation_difference(delta.normalized())
    return obj


def humanoid_blockout(height=1.75, proportions=None, *, name="Humanoid", collection=None):
    """Return an editable full-body T-pose root Empty with named joint anchors.

    proportions accepts heads (4..12) and fractional-height shoulder_width,
    hip_width, torso_depth, arm_length and leg_length. Mesh parts and standard
    anchors (pelvis/spine/chest/neck/head/head_tip; shoulder/elbow/wrist/hand/
    hip/knee/ankle/toe with .L/.R) are direct children of the returned root.
    """
    import bpy

    anchors, p = _anchor_positions(height, proportions)
    height = float(height)
    if collection is None:
        collection = bpy.data.collections.new(name)
        bpy.context.collection.children.link(collection)
    root = bpy.data.objects.new(name, None)
    collection.objects.link(root)
    root.empty_display_type = "PLAIN_AXES"
    root.empty_display_size = height * 0.1
    root["kit.role"] = "humanoid_blockout"
    root["kit.height"] = height
    parts = []
    head_height = height / p["heads"]
    head = geo.make_sphere(head_height / 2, 24, 16, name=name + ".Head",
                           location=anchors["head"], collection=collection)
    head.scale = (0.8, 0.9, 1)
    parts.append(head)
    rings = []
    profiles = [(anchors["pelvis"][2] - height * 0.04, p["hip_width"] * 0.5, 0.5),
                (anchors["spine"][2], p["hip_width"] * 0.43, 0.44),
                (anchors["chest"][2], p["shoulder_width"] * 0.48, 0.54),
                (anchors["shoulder.L"][2], p["shoulder_width"] * 0.47, 0.46)]
    for z, width_fraction, depth_fraction in profiles:
        rings.append({"points": [(height * width_fraction * cos(2 * pi * i / 16),
                                    height * p["torso_depth"] * depth_fraction * sin(2 * pi * i / 16), z)
                                   for i in range(16)], "closed": True})
    parts.append(geo.loft_sections(rings, name=name + ".Torso", collection=collection))
    parts.append(_segment((0, 0, profiles[-1][0]),
                          (0, 0, height - head_height * 0.9),
                          head_height * 0.22, name + ".Neck", collection))
    for side in ("L", "R"):
        for part_name, start, end, radius in (
            ("UpperArm", "shoulder", "elbow", 0.035),
            ("Forearm", "elbow", "wrist", 0.028),
            ("Hand", "wrist", "hand", 0.025),
            ("Thigh", "hip", "knee", 0.052),
            ("Shin", "knee", "ankle", 0.037),
        ):
            parts.append(_segment(anchors[start + "." + side], anchors[end + "." + side],
                                  height * radius, name + "." + part_name + "." + side, collection))
        ankle_x = anchors["ankle." + side][0]
        parts.append(geo.make_box((height * 0.075, height * 0.16, height * 0.06),
                                  name=name + ".Foot." + side,
                                  location=(ankle_x, -height * 0.04, height * 0.03), collection=collection))
        for joint in ("shoulder", "elbow", "hip", "knee"):
            parts.append(geo.make_sphere(height * (0.045 if joint in {"hip", "knee"} else 0.033),
                                         16, 8, name=name + ".Joint." + joint + "." + side,
                                         location=anchors[joint + "." + side], collection=collection))
    for part in parts:
        part.parent = root
        part["kit.role"] = "blockout_mesh"
    for key, point in anchors.items():
        anchor = bpy.data.objects.new(name + ".Anchor." + key, None)
        collection.objects.link(anchor)
        anchor.empty_display_type = "SPHERE"
        anchor.empty_display_size = height * 0.012
        anchor.parent, anchor.location = root, point
        anchor["kit.anchor"] = key
    bpy.context.view_layer.update()
    return root


def _contour_samples(profile, steps=6):
    """Shape-preserving cubic radii avoid hard bands between contour stations."""
    steps = count(steps, "steps", 1)
    samples = []
    for i in range(len(profile) - 1):
        a, b = profile[i], profile[i + 1]
        delta = b[0] - a[0]
        for step in range(steps):
            t = step / steps
            values = [a[0] + delta * t]
            for channel in range(1, 4):
                slope = (b[channel] - a[channel]) / delta
                before = ((a[channel] - profile[i - 1][channel]) / (a[0] - profile[i - 1][0])
                          if i else slope)
                after = ((profile[i + 2][channel] - b[channel]) / (profile[i + 2][0] - b[0])
                         if i + 2 < len(profile) else slope)
                m0 = 2 * before * slope / (before + slope) if before * slope > 0 else 0
                m1 = 2 * after * slope / (after + slope) if after * slope > 0 else 0
                values.append((2*t**3 - 3*t*t + 1)*a[channel] + (t**3 - 2*t*t + t)*delta*m0
                              + (-2*t**3 + 3*t*t)*b[channel] + (t**3 - t*t)*delta*m1)
            samples.append(tuple(values))
    samples.append(profile[-1])
    return samples


def _facial_relief(x, below_crown):
    """Shallow integrated facial planes in head-height units (facing -Y)."""
    nose = .075 * exp(-(x / .085)**2 - ((below_crown - .51) / .18)**2)
    tip = .045 * exp(-(x / .12)**2 - ((below_crown - .59) / .065)**2)
    brow = sum(.065 * exp(-((x - side * .17) / .15)**2
                           - ((below_crown - .32) / .07)**2) for side in (-1, 1))
    sockets = sum(.035 * exp(-((x - side * .17) / .11)**2
                             - ((below_crown - .44) / .075)**2) for side in (-1, 1))
    chin = .025 * exp(-(x / .21)**2 - ((below_crown - .86) / .09)**2)
    return nose + tip + brow + chin - sockets


def _reapply_facial_relief(obj, height, heads):
    """Restore shallow face planes after voxel-union smoothing.

    The initial loft relief is still useful as a remesh seed, but global vertex
    smoothing attenuates it. Reapply along the final smoothed surface normals so
    the final relief follows the mesh rather than the loft's original Y axis.
    """
    import bmesh

    hh = height / heads
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bm.normal_update()
        for vertex in bm.verts:
            below_crown = (height - vertex.co.z) / hh
            relief = _facial_relief(vertex.co.x / hh, below_crown)
            front_weight = max(0, -vertex.normal.y) ** 3
            if relief and front_weight:
                vertex.co += vertex.normal * (hh * relief * front_weight)
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.to_mesh(obj.data)
    finally:
        bm.free()
    obj.data.update()


def _hand_feature_specs(height, anchors, side):
    """Return attached thumb/finger volumes for one side of the hand.

    The palm is carried by the arm loft itself; these low-resolution ellipsoids
    add readable thumb and three grouped finger silhouettes before the final
    voxel union.  Finger groups are staggered in Y and Z so both front and
    side views retain a visible split without creating loose parts.
    """
    sign = 1 if side == "L" else -1
    wrist = anchors["wrist." + side]
    h = float(height)
    features = [("Thumb." + side,
                 (wrist[0] + sign * .035 * h, -.046 * h, wrist[2] - .014 * h),
                 (.030 * h, .026 * h, .018 * h))]
    for index, (cy, cz, length) in enumerate(((-.030, -.008, .040),
                                               (0.000, .002, .046),
                                               (.030, .009, .037))):
        features.append(("Fingers." + side + "." + str(index),
                         (wrist[0] + sign * .103 * h, cy * h, wrist[2] + cz * h),
                         (length * h, .011 * h, .014 * h)))
    return features


def _organic_sections(height, proportions=None):
    """Anatomical contour recipe in metres; shared by creation and validation."""
    try:
        anchors, p = _anchor_positions(height, proportions)
    except (TypeError, OverflowError) as error:
        raise ValueError("height and proportions must contain finite numeric values") from error
    height = float(height)
    hh = height / p["heads"]
    shoulder = anchors["shoulder.L"][2] / height
    pelvis = p["leg_length"]
    waist = pelvis + (shoulder - pelvis) * 0.38
    chest = pelvis + (shoulder - pelvis) * 0.73
    sw, hw, depth = p["shoulder_width"], p["hip_width"], p["torso_depth"]
    # (z/H, half width/H, half depth/H, centre Y/H). Deliberate waist,
    # iliac crest, rib cage and trapezius transitions survive fine remeshing.
    torso = [(pelvis - .065, hw * .30, depth * .34, 0),
             (pelvis - .025, hw * .49, depth * .48, .006),
             (pelvis + .025, hw * .50, depth * .49, .005),
             (waist, hw * .40, depth * .38, 0),
             (chest - .035, sw * .40, depth * .52, -.004),
             (chest, sw * .46, depth * .53, -.004),
             (shoulder - .012, sw * .48, depth * .43, 0),
             (shoulder + .010, sw * .35, depth * .34, .003),
             (shoulder + .032, hh / height * .29, depth * .27, .002),
             (1 - hh / height * .86, hh / height * .24, hh / height * .26, .002)]
    sections = [("Torso", "Z", [(z * height, rx * height, ry * height, cy * height)
                                for z, rx, ry, cy in torso], (0, 0, 0))]
    # Jaw/chin, cheekbones, temples and cranial vault (rather than a ball head).
    head = [(.02, .16, .23, -.04), (.10, .28, .34, -.035),
            (.25, .34, .39, -.015), (.43, .37, .43, 0),
            (.62, .38, .42, .015), (.80, .34, .37, .025),
            (.94, .21, .23, .025), (1, .015, .018, .025)]
    sections.append(("Head", "Z", [(height - hh + z * hh, rx * hh, ry * hh, cy * hh)
                                     for z, rx, ry, cy in head], (0, 0, 0)))
    # Reserve a full hand length within a natural arm-span envelope.
    arm = height * p["arm_length"] * .88
    for side, sign in (("L", 1), ("R", -1)):
        sx = abs(anchors["shoulder." + side][0])
        sz = anchors["shoulder." + side][2] - height * .025
        for joint, extension in (("shoulder", 0), ("elbow", arm * .52),
                                 ("wrist", arm), ("hand", arm + height * .10)):
            anchors[joint + "." + side] = (sign * (sx + extension), 0, sz)
        # Axis parameter, depth radius, vertical radius, Y centre. The elbow,
        # wrist and palm have independent contours, with no stacked joint balls.
        profile = [(-.075 * height, .032 * height, .038 * height, 0),
                   (0, .041 * height, .046 * height, 0),
                   (.22 * arm, .034 * height, .038 * height, 0),
                   (.45 * arm, .025 * height, .027 * height, -.002 * height),
                   (.53 * arm, .023 * height, .024 * height, -.003 * height),
                   (.68 * arm, .030 * height, .028 * height, -.004 * height),
                   (.88 * arm, .019 * height, .019 * height, -.003 * height),
                   (arm, .014 * height, .016 * height, -.002 * height),
                   (arm + .018 * height, .024 * height, .029 * height, -.004 * height),
                   (arm + .042 * height, .033 * height, .041 * height, -.007 * height),
                   (arm + .068 * height, .036 * height, .045 * height, -.009 * height),
                   (arm + .091 * height, .032 * height, .039 * height, -.008 * height),
                   (arm + .110 * height, .024 * height, .030 * height, -.006 * height),
                   (arm + .126 * height, .013 * height, .017 * height, -.004 * height)]
        sections.append(("Arm." + side, "X", [(sign * (sx + x), ry, rz, cy)
                                               for x, ry, rz, cy in profile], (0, 0, sz)))
        hx = anchors["hip." + side][0] * .81
        for joint in ("hip", "knee", "ankle", "toe"):
            old = anchors[joint + "." + side]
            anchors[joint + "." + side] = (hx, old[1], old[2])
        knee = anchors["knee." + side][2] / height
        leg = [(.045, .023, .026, 0), (.075, .025, .029, 0),
               (.13, .030, .037, .006), (.20, .039, .045, .010),
               (knee - .025, .030, .032, -.006), (knee, .032, .034, -.008),
               (knee + .055, .041, .047, 0), (pelvis - .10, .046, .055, .004),
               (pelvis - .025, .046, .057, .004), (pelvis + .02, .035, .049, 0)]
        sections.append(("Leg." + side, "Z", [(z * height, rx * height, ry * height, cy * height)
                                               for z, rx, ry, cy in leg], (hx, 0, 0)))
        # Horizontal cross sections produce a heel, instep and rounded toe box.
        foot = [(.001, .024, .067, -.033), (.014, .035, .087, -.046),
                (.033, .036, .088, -.047), (.052, .031, .063, -.026),
                (.078, .023, .030, -.001)]
        sections.append(("Foot." + side, "Z", [(z * height, rx * height, ry * height, cy * height)
                                                for z, rx, ry, cy in foot], (hx, 0, 0)))
    return sections, anchors, p


def _eye_surface_anchors(height, heads, ray_cast, offset_ratio=-.15):
    """Fit eye centres to the finished local-space face, not a broad Y band."""
    hh = height / heads
    radius = hh * .05
    offset = radius * offset_ratio
    anchors, normals = {}, {}
    for side, sign in (("L", 1), ("R", -1)):
        # Probe the socket level from in front of the head. The hit and normal
        # come from the final voxel-unioned, smoothed and height-baked mesh.
        hit, point, normal, _ = ray_cast((sign * hh * .17, -hh, height - hh * .44), (0, 1, 0))
        length = sqrt(sum(value * value for value in normal))
        if not hit or length <= 1e-8:
            raise RuntimeError("Cannot fit eye anchor to the head surface: " + side)
        normal = tuple(value / length for value in normal)
        key = "eye." + side
        anchors[key] = tuple(point[i] + normal[i] * offset for i in range(3))
        normals[key] = normal
    return anchors, normals, radius, offset


def _eyelid_relief(u, v, surface_depth=0.0, offset_ratio=-.15):
    """Continuous orbital/lid section in globe-radius units.

    A recessed central bed retains the original projection point. The elliptical
    annulus rises outside that bed, wraps the globe flanks and blends back into
    the cheek/brow. It deforms a closed surface rather than cutting an eye hole.
    """
    rho = sqrt(u * u + v * v)
    # The upper lid covers more globe; the lower lid is flatter and wider.
    aperture = .56 - .10 * v / sqrt(v * v + .04)
    q = sqrt((u / 1.10)**2 + (v / aperture)**2)
    outer_width = 1.5 * (offset_ratio + .66)
    if q <= .80 or rho <= .55 or rho >= .80 + outer_width:
        return 0.0
    t = min(1.0, (q - .80) / .40)
    cover = t * t * (3 - 2 * t)
    t = min(1.0, (rho - .55) / .10)
    cover *= t * t * (3 - 2 * t)
    blend = 1.0
    if rho <= .80:
        envelope = offset_ratio + .06 + sqrt(1 - rho * rho)
    else:
        # Match the globe section's value and slope, then flatten smoothly into
        # the cheek. A constant-height torus here would produce swollen goggles.
        t = (rho - .80) / outer_width
        blend = 1 - t * t * (3 - 2 * t)
        envelope = (offset_ratio + .66) * (1 - t)**2
    return (envelope - surface_depth * blend) * cover


def _sculpt_eyelids(obj, eye_anchors, eye_normals, radius, offset_ratio):
    """Refine only the orbital patches and displace their existing skin.

    Subdivision shares all boundary edges with the surrounding skull; neither
    new disconnected objects nor open boundaries are introduced. Working after
    voxel smoothing keeps these millimetre-scale lids from being erased.
    """
    import bmesh
    from mathutils import Vector

    frames = []
    for key, anchor in eye_anchors.items():
        normal = Vector(eye_normals[key])
        horizontal = Vector((-normal.y, normal.x, 0)).normalized()
        vertical = normal.cross(horizontal).normalized()
        surface = Vector(anchor) - normal * radius * offset_ratio
        frames.append((surface, normal, horizontal, vertical))
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        edges = set()
        for face in bm.faces:
            centre = face.calc_center_median()
            for surface, normal, horizontal, vertical in frames:
                delta = (centre - surface) / radius
                if (abs(delta.dot(normal)) < 1.5
                        and (delta.dot(horizontal) / 2.9)**2
                        + (delta.dot(vertical) / 2.3)**2 < 1):
                    edges.update(face.edges)
                    break
        bmesh.ops.subdivide_edges(bm, edges=list(edges), cuts=3, use_grid_fill=True)
        # A second, smaller refinement keeps the skin/globe intersection smooth
        # without multiplying the entire head/body triangle budget.
        edges = set()
        for face in bm.faces:
            centre = face.calc_center_median()
            for surface, normal, horizontal, vertical in frames:
                delta = (centre - surface) / radius
                if (abs(delta.dot(normal)) < 1.5
                        and delta.dot(horizontal)**2 + delta.dot(vertical)**2 < 1.35**2):
                    edges.update(face.edges)
                    break
        bmesh.ops.subdivide_edges(bm, edges=list(edges), cuts=1, use_grid_fill=True)
        # Resolve transition n-gons while the patch is still unsculpted. Letting
        # render-time tessellation choose diagonals after deformation can bridge
        # across refined boundary edges and create tiny overlapping triangles.
        bmesh.ops.triangulate(bm, faces=[face for face in bm.faces if len(face.verts) > 4])
        for vertex in bm.verts:
            original = vertex.co.copy()
            displacement = Vector((0, 0, 0))
            for surface, normal, horizontal, vertical in frames:
                delta = (original - surface) / radius
                if abs(delta.dot(normal)) < 1.5:
                    relief = _eyelid_relief(delta.dot(horizontal), delta.dot(vertical),
                                            delta.dot(normal), offset_ratio)
                    displacement += normal * (radius * relief)
            vertex.co = original + displacement
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.to_mesh(obj.data)
    finally:
        bm.free()
    obj.data.update()


def build_organic_base(height=1.75, proportions=None, *, name='CharacterBody', collection=None,
                       eye_offset_ratio=-.15):
    """Return one closed, smooth anatomical mesh, facing -Y in a Z-up T pose.

    Accepts the same proportion keys as humanoid_blockout (including 4..12
    heads). Contour lofts define the silhouette; a fine H/300 voxel union welds
    their intersections. This is a sculpt/retopology base, not animation-ready
    quad topology. Dimensions are baked and the sole is exactly at Z=0.

    ``obj['kit.anchors']`` includes local-space rest centres ``eye.L`` and
    ``eye.R`` (+X is left). Each socket is ray-projected onto the finished face,
    then offset along its outward surface normal by ``eye_offset_ratio`` times
    the recommended globe radius. This keyword accepts finite values in
    [-.5, .5] and defaults to -.15 (slightly inside the socket bed).
    ``kit.eye_radius = (height / heads) * .05`` and signed ``kit.eye_offset``
    are metres; ``kit.eye_offset_ratio`` stores the dimensionless setting and
    ``kit.eye_normals`` the outward unit normals. At default proportions the
    radius is 11.67 mm and the signed centre offset is -1.75 mm.

    A locally refined, closed orbital surface wraps the globe with stronger
    upper-lid coverage and a flatter lower lid. This remains a sculpt base,
    not a finished anatomical face or animation-ready eyelid topology.
    No eyeball objects are created. Place a sphere with the recommended radius
    directly at ``obj.matrix_world @ Vector(obj['kit.anchors']['eye.L'])``;
    the anchor already includes the offset. For the previous protruding globe
    placement, explicitly pass ``eye_offset_ratio=.5``. These are rest
    landmarks, not pose constraints; attach rigid eyeballs to the head bone
    for animation instead of assigning blended neck weights. Custom globe
    sizes need matching skin/lid geometry as well as a matching centre offset.
    """
    sections, anchors, p = _organic_sections(height, proportions)
    try:
        eye_offset_ratio = float(eye_offset_ratio)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("eye_offset_ratio must be finite and between -.5 and .5") from error
    if not isfinite(eye_offset_ratio) or not -.5 <= eye_offset_ratio <= .5:
        raise ValueError("eye_offset_ratio must be finite and between -.5 and .5")
    height = float(height)
    import bpy
    import bmesh

    collection = collection if collection is not None else bpy.context.collection
    parts = []
    obj = None
    try:
        for label, axis, profile, origin in sections:
            rings = []
            for position, r1, r2, cy in _contour_samples(profile):
                ring = []
                for i in range(count(32, "segments")):
                    angle = 2 * pi * i / 32
                    if axis == "Z":
                        point = (origin[0] + r1 * cos(angle), cy + r2 * sin(angle), position)
                        if label == "Head":
                            hh = height / p["heads"]
                            relief = _facial_relief(point[0] / hh, (height - position) / hh)
                            point = (point[0], point[1] - hh * max(0, -sin(angle))**3 * relief, point[2])
                    else:
                        point = (position, cy + r1 * cos(angle), origin[2] + r2 * sin(angle))
                    ring.append(point)
                rings.append(ring)
            parts.append(geo.loft_sections(rings, name=name + "." + label, collection=collection))
        # Hand volumes merge into the loft; face relief is already integrated
        # in head rings, avoiding stacked cheek/brow spheres or a pointed nose.
        features = []
        for side in ("L", "R"):
            features.extend(_hand_feature_specs(height, anchors, side))
        for label, centre, radii in features:
            part = geo.make_sphere(1, 24, 16, name=name + "." + label, collection=collection)
            for vertex in part.data.vertices:
                vertex.co = tuple(centre[i] + vertex.co[i] * radii[i] for i in range(3))
            parts.append(part)
        mesh = bpy.data.meshes.new(name + "Mesh")
        bm = bmesh.new()
        try:
            for part in parts:
                bm.from_mesh(part.data)
            bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
            bm.to_mesh(mesh)
        finally:
            bm.free()
        obj = bpy.data.objects.new(name, mesh)
        collection.objects.link(obj)
        with object_context([obj]):
            modifier = obj.modifiers.new("Seamless anatomical union", "REMESH")
            modifier.mode = "VOXEL"
            modifier.voxel_size = height / 300
            modifier.use_smooth_shade = True
            bpy.ops.object.modifier_apply(modifier=modifier.name)
        bm = bmesh.new()
        try:
            bm.from_mesh(obj.data)
            for _ in range(6):
                bmesh.ops.smooth_vert(bm, verts=list(bm.verts), factor=.4,
                                      use_axis_x=True, use_axis_y=True, use_axis_z=True)
            bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
            bm.to_mesh(obj.data)
        finally:
            bm.free()
        low = min(v.co.z for v in obj.data.vertices)
        span = max(v.co.z for v in obj.data.vertices) - low
        for vertex in obj.data.vertices:
            vertex.co.z = (vertex.co.z - low) * height / span
        _reapply_facial_relief(obj, height, p["heads"])
        for face in obj.data.polygons:
            face.use_smooth = True
        obj.data.update()
        obj["kit.role"] = "organic_body"
        obj["kit.height"] = height
        obj["kit.heads"] = p["heads"]
        # Object.ray_cast reads evaluated geometry; publish the final mesh edits
        # before probing so it cannot use the pre-height-bake BVH cache.
        bpy.context.view_layer.update()
        eye_anchors, eye_normals, eye_radius, eye_offset = _eye_surface_anchors(
            height, p["heads"], obj.ray_cast, eye_offset_ratio)
        _sculpt_eyelids(obj, eye_anchors, eye_normals, eye_radius, eye_offset_ratio)
        for face in obj.data.polygons:
            face.use_smooth = True
        bpy.context.view_layer.update()
        # Refit with the same algorithm to the finished closed orbital surface.
        # The socket bed stays fixed; the explicit ratio controls globe depth.
        eye_anchors, eye_normals, eye_radius, eye_offset = _eye_surface_anchors(
            height, p["heads"], obj.ray_cast, eye_offset_ratio)
        anchors.update(eye_anchors)
        # Extra eye landmarks do not alter the 22 joint anchors or rig bones.
        obj["kit.anchors"] = {key: list(value) for key, value in anchors.items()}
        obj["kit.eye_radius"] = eye_radius
        obj["kit.eye_offset"] = eye_offset
        obj["kit.eye_offset_ratio"] = eye_offset_ratio
        obj["kit.eye_normals"] = {key: list(value) for key, value in eye_normals.items()}
        bpy.context.view_layer.update()
        return obj
    except Exception:
        if obj is not None:
            mesh = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        raise
    finally:
        for part in parts:
            mesh = part.data
            bpy.data.objects.remove(part, do_unlink=True)
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)


def _garment_interval(z_min, z_max, low, high):
    """Validate a world-Z crop; default to hip through the base of the neck."""
    span = high - low
    if span <= 1e-9:
        raise ValueError("Body must have non-zero world height")
    lower = low + span * .48 if z_min is None else float(z_min)
    upper = low + span * .85 if z_max is None else float(z_max)
    if not all(isfinite(z) for z in (lower, upper)) or lower >= upper:
        raise ValueError("z_min and z_max must be finite and z_min < z_max")
    if lower >= high or upper <= low:
        raise ValueError("Garment height interval does not intersect the body")
    return lower, upper


def _collar_weight(x, z, upper, height, half_width):
    """Smooth chest-only pin band; sleeves retain their original weights."""
    band = max(height * .055, 1e-8)
    vertical = max(0, min(1, (z - (upper - band)) / band))
    central = max(0, min(1, (half_width * .82 - abs(x)) / max(half_width * .25, 1e-8)))
    return vertical * vertical * (3 - 2 * vertical) * central


def create_garment_shell(body_obj, *, z_min=None, z_max=None, clearance=0.008, thickness=0.01, name='Garment'):
    """Crop a world-Z body surface, offset it in world metres and thicken outward.

    The current evaluated body shape is baked (including existing pose). The
    shell copies source groups but no armature modifier, avoiding double pose
    evaluation. Bind it after creation when further animation is required.
    Upper central edges converge to chest; sleeve weights remain intact.
    Organic-body sleeves end at wrist anchors (including evaluated rig pose):
    finger webs are intentionally not covered; use a separate glove recipe.
    No shrinking subdivision is added.
    """
    try:
        clearance = positive(clearance, "clearance")
        thickness = positive(thickness, "thickness")
        bodies = objects_list(body_obj) if body_obj is not None else []
    except (TypeError, OverflowError) as error:
        raise ValueError("Expected a mesh object and finite positive distances") from error
    if len(bodies) != 1 or getattr(bodies[0], "type", None) != "MESH":
        raise ValueError("body_obj must be one mesh object")
    body_obj = bodies[0]
    if getattr(body_obj, "mode", "OBJECT") != "OBJECT":
        raise ValueError("body_obj must be in OBJECT mode")
    import bpy
    import bmesh
    from mathutils import Vector

    bpy.context.view_layer.update()
    evaluated = body_obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    source = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=bpy.context.evaluated_depsgraph_get())
    bm = bmesh.new()
    mesh, obj = None, None
    try:
        bm.from_mesh(source)
        bm.transform(body_obj.matrix_world)
        if body_obj.matrix_world.determinant() < 0:
            bmesh.ops.reverse_faces(bm, faces=list(bm.faces))
        if not bm.verts or not bm.faces:
            raise ValueError("body_obj must contain a surface")
        low, high = min(v.co.z for v in bm.verts), max(v.co.z for v in bm.verts)
        if z_max is None and body_obj.get("kit.heads"):
            z_max = high - (high - low) / body_obj["kit.heads"] * 1.02
        lower, upper = _garment_interval(z_min, z_max, low, high)
        # Exact level hems avoid a ragged staircase through chest polygons.
        for level, normal in ((lower, (0, 0, 1)), (upper, (0, 0, -1))):
            bmesh.ops.bisect_plane(bm, geom=list(bm.verts) + list(bm.edges) + list(bm.faces),
                                   dist=1e-7, plane_co=(0, 0, level), plane_no=normal,
                                   clear_inner=True, clear_outer=False)
        # Organic garments end at the wrist: finger webs cannot accommodate a
        # positive clothing gap and are intentionally outside this garment API.
        anchors = body_obj.get("kit.anchors")
        armatures = [m.object for m in body_obj.modifiers if m.type == "ARMATURE" and m.object]
        if anchors:
            for side in ("L", "R"):
                wrist = Vector(anchors["wrist." + side])
                direction = Vector(anchors["hand." + side]) - wrist
                point = body_obj.matrix_world @ wrist
                normal = body_obj.matrix_world.to_3x3().inverted().transposed() @ direction
                if armatures and armatures[0].pose.bones.get("hand." + side):
                    rig = armatures[0]
                    bone = rig.pose.bones["hand." + side]
                    point = rig.matrix_world @ bone.head
                    normal = rig.matrix_world.to_3x3() @ (bone.tail - bone.head)
                bmesh.ops.bisect_plane(bm, geom=list(bm.verts) + list(bm.edges) + list(bm.faces),
                                       dist=1e-7, plane_co=point, plane_no=normal.normalized(),
                                       clear_inner=False, clear_outer=True)
        if not bm.faces:
            raise ValueError("Garment interval contains no body surface")
        bm.normal_update()
        for vertex in bm.verts:
            vertex.co += vertex.normal * clearance
        bm.to_mesh(mesh := bpy.data.meshes.new(name + "Mesh"))
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        collection = body_obj.users_collection[0] if body_obj.users_collection else bpy.context.collection
        collection.objects.link(obj)
        for group in body_obj.vertex_groups:
            obj.vertex_groups.new(name=group.name)
        chest = obj.vertex_groups.get("chest") or obj.vertex_groups.new(name="chest")
        pin = obj.vertex_groups.get("PIN_Collar") or obj.vertex_groups.new(name="PIN_Collar")
        centre_x = (min(v.co.x for v in mesh.vertices) + max(v.co.x for v in mesh.vertices)) / 2
        half_width = max(abs(v.co.x - centre_x) for v in mesh.vertices)
        for vertex in mesh.vertices:
            weight = _collar_weight(vertex.co.x - centre_x, vertex.co.z, upper,
                                    high - low, min(half_width, (high - low) * .145))
            if weight <= 0:
                continue
            original = [(g.group, g.weight) for g in vertex.groups if g.group != pin.index]
            total = sum(value for _, value in original)
            for index, value in original:
                obj.vertex_groups[index].add([vertex.index], (1 - weight) * value / max(total, 1e-8), "REPLACE")
            previous = next((value / max(total, 1e-8) for index, value in original if index == chest.index), 0)
            chest.add([vertex.index], weight + (1 - weight) * previous, "REPLACE")
            pin.add([vertex.index], weight, "REPLACE")
        solid = obj.modifiers.new("Outward garment thickness", "SOLIDIFY")
        solid.thickness, solid.offset = thickness, 1.0
        # Even-thickness miters can grow unbounded around near-opposing shell
        # normals in tight concavities (notably armpits), sending the outer
        # layer back into the body. Keep thickness displacement bounded by
        # the requested length while retaining the original cleared surface.
        solid.use_even_offset = False
        solid.use_quality_normals = True
        for face in mesh.polygons:
            face.use_smooth = True
        obj["kit.role"], obj["kit.body"] = "garment_shell", body_obj.name
        obj["kit.clearance"], obj["kit.thickness"] = clearance, thickness
        obj["kit.z_min"], obj["kit.z_max"] = lower, upper
        bpy.context.view_layer.update()
        return obj
    except Exception:
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)
        raise
    finally:
        bm.free()
        evaluated.to_mesh_clear()


def _symmetry_direction(direction):
    aliases = {prefix + "_" + axis: sign + axis for prefix, sign in
               (("NEGATIVE", "-"), ("POSITIVE", "")) for axis in "XYZ"}
    aliases.update({"+" + axis: axis for axis in "XYZ"})
    value = aliases.get(direction, direction)
    if value not in {"-X", "X", "-Y", "Y", "-Z", "Z"}:
        raise ValueError("Invalid symmetrize direction")
    return value


def symmetrize_mesh(obj, direction="NEGATIVE_X", threshold=0.0001):
    """Copy one mesh half across an axis with welded centre seam; return obj.

    Accepts NEGATIVE_X/POSITIVE_X (and Y/Z), or native BMesh -X/+X aliases.
    """
    import bmesh

    if obj.type != "MESH" or obj.mode != "OBJECT":
        raise ValueError("Symmetrize requires a mesh in OBJECT mode")
    direction = _symmetry_direction(direction)
    threshold = positive(threshold, "threshold", zero=True)
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bmesh.ops.symmetrize(bm, input=list(bm.verts) + list(bm.edges) + list(bm.faces),
                            dist=threshold, direction=direction)
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()
    return obj


def _bone_specs():
    specs = [("pelvis", "pelvis", "spine", None),
             ("spine", "spine", "chest", "pelvis"),
             ("chest", "chest", "neck", "spine"),
             ("neck", "neck", "head", "chest"),
             ("head", "head", "head_tip", "neck")]
    for side in ("L", "R"):
        suffix = "." + side
        specs.extend([
            ("clavicle" + suffix, "chest", "shoulder" + suffix, "chest"),
            ("upper_arm" + suffix, "shoulder" + suffix, "elbow" + suffix, "clavicle" + suffix),
            ("forearm" + suffix, "elbow" + suffix, "wrist" + suffix, "upper_arm" + suffix),
            ("hand" + suffix, "wrist" + suffix, "hand" + suffix, "forearm" + suffix),
            ("thigh" + suffix, "hip" + suffix, "knee" + suffix, "pelvis"),
            ("shin" + suffix, "knee" + suffix, "ankle" + suffix, "thigh" + suffix),
            ("foot" + suffix, "ankle" + suffix, "toe" + suffix, "shin" + suffix),
        ])
    return specs


def create_rig_from_anchors(anchors, *, name="HumanoidRig", collection=None):
    """Return an armature built from a blockout root or name->world-point map.

    A dictionary may map standard anchor names to 3D coordinates or objects.
    Object anchors use matrix_world.translation. Bones share .L/.R names and
    have one closed parent hierarchy; no constraints or external files needed.
    """
    import bpy
    from mathutils import Vector

    bpy.context.view_layer.update()
    if not isinstance(anchors, dict):
        anchors = {child.get("kit.anchor"): child for child in anchors.children_recursive
                   if child.get("kit.anchor")}
    specs = _bone_specs()
    required = {key for _, head, tail, _ in specs for key in (head, tail)}
    missing = required - set(anchors)
    if missing:
        raise ValueError("Missing rig anchors: " + ", ".join(sorted(missing)))
    points = {}
    for key in required:
        value = anchors[key]
        point = Vector(value.matrix_world.translation if hasattr(value, "matrix_world") else value)
        if len(point) != 3 or not all(isfinite(component) for component in point):
            raise ValueError("Anchor must have 3 finite world coordinates: " + key)
        points[key] = point
    if any((points[tail] - points[head]).length <= 1e-8 for _, head, tail, _ in specs):
        raise ValueError("Rig bones must have non-zero length")
    armature = bpy.data.armatures.new(name + "Data")
    rig = bpy.data.objects.new(name, armature)
    collection = collection if collection is not None else bpy.context.view_layer.active_layer_collection.collection
    collection.objects.link(rig)
    bpy.context.view_layer.update()
    rig.show_in_front = True
    with object_context([rig], mode="EDIT"):
        bones = {}
        for bone_name, head, tail, parent in specs:
            bone = armature.edit_bones.new(bone_name)
            bone.head, bone.tail = points[head], points[tail]
            if parent:
                bone.parent = bones[parent]
                bone.use_connect = (bone.head - bones[parent].tail).length <= 1e-8
            bones[bone_name] = bone
    rig["kit.role"] = "humanoid_rig"
    return rig


def _distance_to_segment(point, start, end):
    delta = [b - a for a, b in zip(start, end)]
    length_squared = sum(v * v for v in delta)
    parameter = sum((p - a) * d for p, a, d in zip(point, start, delta)) / length_squared if length_squared else 0
    parameter = max(0, min(1, parameter))
    return sqrt(sum((p - (a + parameter * d)) ** 2 for p, a, d in zip(point, start, delta)))


def bind_automatic_weights_clean(meshes, rig, max_influences=4, threshold=1e-5):
    """Auto-bind mesh(es), cap/normalize deform weights and fill zero weights.

    Zero-weight vertices fall back to the closest deform-bone segment in world
    space. Non-deform vertex groups are preserved. Returns the mesh-object list;
    visual deformation/heat-weight quality still needs pose-based validation.
    Meshes and rig must be visible and linked to the active view layer.
    """
    import bpy

    meshes = objects_list(meshes)
    if not meshes or any(obj.type != "MESH" for obj in meshes) or rig.type != "ARMATURE":
        raise ValueError("Binding requires mesh objects and an armature")
    max_influences = count(max_influences, "max_influences", 1)
    threshold = positive(threshold, "threshold", zero=True)
    if threshold >= 1:
        raise ValueError("threshold must be <1")
    bones = [bone for bone in rig.data.bones if bone.use_deform]
    if not bones:
        raise ValueError("Armature has no deform bones")
    with object_context(meshes + [rig], active=rig):
        bpy.ops.object.parent_set(type="ARMATURE_AUTO", keep_transform=True)
    bpy.context.view_layer.update()
    bone_segments = [(bone.name, tuple(rig.matrix_world @ bone.head_local),
                      tuple(rig.matrix_world @ bone.tail_local)) for bone in bones]
    names = {bone.name for bone in bones}
    for obj in meshes:
        groups = {name: obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name) for name in names}
        group_indices = {group.index: group for group in groups.values()}
        for vertex in obj.data.vertices:
            weights = [(group_indices[item.group], float(item.weight))
                       for item in vertex.groups if item.group in group_indices and item.weight > threshold]
            weights.sort(key=lambda item: item[1], reverse=True)
            weights = weights[:max_influences]
            if not weights:
                point = tuple(obj.matrix_world @ vertex.co)
                nearest = min(bone_segments, key=lambda item: _distance_to_segment(point, item[1], item[2]))[0]
                weights = [(groups[nearest], 1.0)]
            total = sum(weight for _, weight in weights)
            # Snapshot integer indices before mutation invalidates RNA entries.
            assigned_indices = [item.group for item in vertex.groups if item.group in group_indices]
            for index in assigned_indices:
                group_indices[index].remove([vertex.index])
            for group, weight in weights:
                group.add([vertex.index], weight / total, "REPLACE")
    return meshes
