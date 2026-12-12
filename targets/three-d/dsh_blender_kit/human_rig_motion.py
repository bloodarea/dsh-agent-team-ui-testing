"""SMPL-H/SMPL-X motion continuation with NumPy-only offline pose solving.

Source convention is SMPL's right-handed Y-up, metres, local joint rotations;
Blender construction converts it to Z-up, facing -Y. No model weights are loaded.
Blender modules are deliberately imported only inside Blender-facing functions.
"""

from hashlib import sha256
from pathlib import Path

import numpy as np

__all__ = ["parse_smplh_npz", "build_armature_from_motion", "align_mesh_to_rig"]

# SMPL-X's first 22 joints are shared with SMPL-H; SMPL-X inserts jaw/eyes
# before the 30 hand joints. The order follows smplx/joint_names.py upstream.
_BODY_NAMES = (
    "pelvis", "left_hip", "right_hip", "spine1", "left_knee", "right_knee",
    "spine2", "left_ankle", "right_ankle", "spine3", "left_foot", "right_foot",
    "neck", "left_collar", "right_collar", "head", "left_shoulder",
    "right_shoulder", "left_elbow", "right_elbow", "left_wrist", "right_wrist",
)
_BODY_PARENTS = (-1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19)
_FINGERS = ("index", "middle", "pinky", "ring", "thumb")
_Y_TO_Z = np.array(((1., 0., 0.), (0., 0., -1.), (0., 1., 0.)))


def _skeleton(model):
    """Return official SMPL-H (52) or SMPL-X (55) names and parent indices."""
    if model not in {"smplh", "smplx"}:
        raise ValueError("model must be 'smplh' or 'smplx'")
    names, parents = list(_BODY_NAMES), list(_BODY_PARENTS)
    if model == "smplx":
        names.extend(("jaw", "left_eye_smplhf", "right_eye_smplhf"))
        parents.extend((15, 15, 15))
    for side, wrist in (("left", 20), ("right", 21)):
        for finger in _FINGERS:
            start = len(names)
            names.extend(side + "_" + finger + str(i) for i in (1, 2, 3))
            parents.extend((wrist, start, start + 1))
    return names, parents


def _validate_parents(parents, joint_count):
    values = np.asarray(parents)
    if values.shape != (joint_count,) or not np.issubdtype(values.dtype, np.integer):
        raise ValueError("parents must contain one integer per joint")
    result = [int(value) for value in values]
    if result[0] != -1 or any(parent < 0 or parent >= i for i, parent in enumerate(result[1:], 1)):
        raise ValueError("parents must have pelvis root -1 and topologically ordered, acyclic children")
    return result


def _finite_array(value, label):
    try:
        array = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as error:
        raise ValueError(label + " must contain numeric values") from error
    if not np.all(np.isfinite(array)):
        raise ValueError(label + " must contain only finite values")
    return array


def _unit_quaternions(value):
    q = _finite_array(value, "quaternions")
    if q.shape[-1:] != (4,):
        raise ValueError("quaternions must have final dimension 4 (wxyz)")
    norm = np.linalg.norm(q, axis=-1, keepdims=True)
    if np.any(norm < 1e-12):
        raise ValueError("quaternions must be nonzero")
    return q / norm


def _continuous_quaternions(value):
    q = _unit_quaternions(value).copy()
    if len(q) > 1:
        signs = np.where(np.sum(q[1:] * q[:-1], axis=-1) < 0, -1., 1.)
        q[1:] *= np.cumprod(signs, axis=0)[..., None]
    return q


def _axis_angle_to_quaternion(value):
    """Convert (..., 3) radians to unit (..., 4) quaternions, scalar first."""
    aa = _finite_array(value, "axis-angle rotations")
    if aa.shape[-1:] != (3,):
        raise ValueError("axis-angle rotations must have final dimension 3")
    angle = np.linalg.norm(aa, axis=-1, keepdims=True)
    factor = .5 * np.sinc(angle / (2 * np.pi))
    return np.concatenate((np.cos(angle / 2), aa * factor), axis=-1)


def _quaternion_to_matrix(value):
    """Convert scalar-first quaternions to right-handed rotation matrices."""
    w, x, y, z = np.moveaxis(_unit_quaternions(value), -1, 0)
    return np.stack((
        1 - 2*(y*y + z*z), 2*(x*y - z*w), 2*(x*z + y*w),
        2*(x*y + z*w), 1 - 2*(x*x + z*z), 2*(y*z - x*w),
        2*(x*z - y*w), 2*(y*z + x*w), 1 - 2*(x*x + y*y),
    ), axis=-1).reshape(w.shape + (3, 3))


def _matrix_to_quaternion(value):
    """Stable NumPy conversion, including 180-degree rotations; no mathutils."""
    matrices = _finite_array(value, "rotation matrices")
    if matrices.shape[-2:] != (3, 3):
        raise ValueError("rotation matrices must have final dimensions (3, 3)")
    m = matrices.reshape((-1, 3, 3))
    if not (np.allclose(np.swapaxes(m, -1, -2) @ m, np.eye(3), atol=5e-4, rtol=0)
            and np.allclose(np.linalg.det(m), 1, atol=5e-4, rtol=0)):
        raise ValueError("rotation matrices must be orthonormal with determinant +1")
    # Select the largest quaternion component; division is safe even at pi.
    candidates = np.stack((1 + np.trace(m, axis1=1, axis2=2),
                           1 + m[:, 0, 0] - m[:, 1, 1] - m[:, 2, 2],
                           1 - m[:, 0, 0] + m[:, 1, 1] - m[:, 2, 2],
                           1 - m[:, 0, 0] - m[:, 1, 1] + m[:, 2, 2]), axis=1)
    branch = np.argmax(candidates, axis=1)
    q = np.empty((len(m), 4))
    for component in range(4):
        mask = branch == component
        a = m[mask]
        s = 2 * np.sqrt(np.maximum(candidates[mask, component], 0))
        if component == 0:
            values = (s/4, (a[:, 2, 1]-a[:, 1, 2])/s,
                      (a[:, 0, 2]-a[:, 2, 0])/s, (a[:, 1, 0]-a[:, 0, 1])/s)
        elif component == 1:
            values = ((a[:, 2, 1]-a[:, 1, 2])/s, s/4,
                      (a[:, 0, 1]+a[:, 1, 0])/s, (a[:, 0, 2]+a[:, 2, 0])/s)
        elif component == 2:
            values = ((a[:, 0, 2]-a[:, 2, 0])/s, (a[:, 0, 1]+a[:, 1, 0])/s,
                      s/4, (a[:, 1, 2]+a[:, 2, 1])/s)
        else:
            values = ((a[:, 1, 0]-a[:, 0, 1])/s, (a[:, 0, 2]+a[:, 2, 0])/s,
                      (a[:, 1, 2]+a[:, 2, 1])/s, s/4)
        q[mask] = np.stack(values, axis=1)
    q = _unit_quaternions(q)
    q[q[:, 0] < 0] *= -1
    return q.reshape(matrices.shape[:-2] + (4,))


def _quaternion_to_axis_angle(value):
    q = _unit_quaternions(value).copy()
    q *= np.where(q[..., :1] < 0, -1., 1.)
    length = np.linalg.norm(q[..., 1:], axis=-1, keepdims=True)
    factor = np.full_like(length, 2.)
    np.divide(2 * np.arctan2(length, q[..., :1]), length, out=factor, where=length > 1e-12)
    return q[..., 1:] * factor


def _decode_rotations(value):
    poses = _finite_array(value, "poses")
    if poses.ndim == 2 and poses.shape[1] in (52*3, 55*3):
        poses = poses.reshape((len(poses), -1, 3))
    if poses.ndim == 3 and poses.shape[-1] == 3:
        q, source = _axis_angle_to_quaternion(poses), "axis_angle"
    elif poses.ndim == 4 and poses.shape[-2:] == (3, 3):
        q, source = _matrix_to_quaternion(poses), "rotmat"
    elif poses.ndim == 3 and poses.shape[-1] == 4:
        q, source = _unit_quaternions(poses), "quaternion"
    else:
        raise ValueError("poses shape must be (F,52/55,3), (F,156/165), (F,52/55,3,3) or (F,52/55,4)")
    if not len(q):
        raise ValueError("poses must contain at least one frame")
    if q.shape[1] not in (52, 55):
        raise ValueError("poses joint count must be 52 (SMPL-H) or 55 (SMPL-X); got " + str(q.shape[1]))
    return _continuous_quaternions(q), source


def _field(data, aliases, warnings, *, required=False):
    found = [name for name in aliases if name in data]
    if not found:
        if required:
            raise ValueError("Missing required field '" + aliases[0] + "' (accepted: " + ", ".join(aliases) + ")")
        return None
    if len(found) > 1:
        warnings.append("Ambiguous fields " + ", ".join(found) + "; using '" + found[0] + "' by documented precedence")
    elif found[0] != aliases[0]:
        warnings.append("Using '" + found[0] + "' as alias for '" + aliases[0] + "'")
    return data[found[0]]


def parse_smplh_npz(path, *, model="smplh"):
    """Read a non-pickled motion NPZ without importing Blender or model libraries.

    Contract required keys: model, poses, translations, joints, parents,
    jointNames, frameCount, jointCount, warnings. poses is (F,J,3) axis-angle
    radians; translations is (F,3) metres; joints is (J,3) *rest* positions or
    None. parents uses -1 for pelvis, then official topological SMPL ordering.

    Diagnostic extension keys: rotations (F,J,4), rotationsFormat="quaternion_wxyz",
    rotationFormat (the INPUT encoding: axis_angle / rotmat / quaternion),
    rootTranslation (alias of translations), fps, upAxis. All coordinates retain
    source axes here; construction converts Y-up to Blender Z-up.

    Input: poses, trans, optional fps / mocap_framerate / mocap_frame_rate,
    optional rest_joints / J / joints and parents / joint_names / up_axis.
    Poses accepts (F,J,3), flattened (F,3*J), (F,J,3,3), or wxyz (F,J,4).
    J=52 means SMPL-H, J=55 means SMPL-X (shape detection warns on override).
    Aliases rotations/rotmat/pose/full_pose and translations/transl/rootTranslation
    are accepted with warnings. Multiple aliases use the order listed above and
    warn. Missing poses/trans, mismatched frames, unsupported joints and invalid
    values are errors. Missing fps defaults to 30 with a warning; missing names
    and rest joints warn about official ordering and approximate rest offsets.
    No gender/betas body-model inference or hand-PCA expansion is performed.
    """
    model = str(model).lower().replace("-", "").replace("_", "")
    _skeleton(model)
    if Path(path).suffix.lower() != ".npz":
        raise ValueError("motion path must point to a .npz file")
    warnings = []
    try:
        loaded = np.load(path, allow_pickle=False)
    except (ValueError, OSError) as error:
        raise ValueError("Cannot read motion NPZ: " + str(error)) from error
    if not isinstance(loaded, np.lib.npyio.NpzFile):
        raise ValueError("motion input must be an NPZ archive")
    with loaded as data:
        rotations, source = _decode_rotations(_field(
            data, ("poses", "rotations", "rotmat", "pose", "full_pose"), warnings, required=True))
        frames, count = rotations.shape[:2]
        actual_model = "smplh" if count == 52 else "smplx"
        if actual_model != model:
            warnings.append("Detected " + actual_model + " (" + str(count) + " joints); overriding model=" + model)
        names, parents = _skeleton(actual_model)
        translations = _finite_array(_field(
            data, ("trans", "translations", "transl", "rootTranslation"), warnings, required=True), "trans")
        if translations.shape != (frames, 3):
            raise ValueError("trans shape/frame count must match poses: expected " + str((frames, 3)) + ", got " + str(translations.shape))
        supplied_names = _field(data, ("joint_names", "jointNames"), warnings)
        if supplied_names is None:
            warnings.append("Missing joint_names; assuming official " + actual_model + " joint order (pelvis first)")
        else:
            supplied_names = np.asarray(supplied_names)
            decoded = [value.decode("utf-8") if isinstance(value, bytes) else str(value)
                       for value in supplied_names.ravel()]
            if supplied_names.shape != (count,) or decoded != names:
                raise ValueError("joint_names must match the official " + actual_model + " joint order")
        if "parents" in data:
            if _validate_parents(data["parents"], count) != parents:
                raise ValueError("parents must match official " + actual_model + " hierarchy")
        rest = _field(data, ("rest_joints", "J", "joints"), warnings)
        if rest is not None:
            rest = _finite_array(rest, "rest joints")
            if rest.shape == (frames, count, 3):
                warnings.append("Animated joints are not rest_joints; ignoring them and using explicit approximate rest offsets")
                rest = None
            elif rest.shape != (count, 3):
                raise ValueError("rest_joints must have shape " + str((count, 3)))
        if rest is None:
            warnings.append("Missing rest_joints; build uses official hierarchy + explicit approximate rest offsets, not betas/gender geometry")
        rate = _field(data, ("fps", "mocap_framerate", "mocap_frame_rate"), warnings)
        if rate is None:
            rate = 30.
            warnings.append("Missing fps; assuming 30 fps")
        rate = _finite_array(rate, "fps")
        if rate.size != 1 or float(rate.reshape(-1)[0]) <= 0:
            raise ValueError("fps must be one finite positive number")
        rate = float(rate.reshape(-1)[0])
        up_axis = "Y"
        if "up_axis" in data:
            raw_axis = np.asarray(data["up_axis"])
            if raw_axis.size != 1:
                raise ValueError("up_axis must be 'Y' or 'Z'")
            axis_value = raw_axis.reshape(-1)[0]
            up_axis = (axis_value.decode("utf-8") if isinstance(axis_value, bytes) else str(axis_value)).upper()
            if up_axis not in {"Y", "Z"}:
                raise ValueError("up_axis must be 'Y' or 'Z'")
        else:
            warnings.append("Missing up_axis; assuming SMPL right-handed Y-up local rotations and metre translations")
        if source == "quaternion":
            warnings.append("Quaternion input interpreted as scalar-first wxyz and normalized")
    aa = _quaternion_to_axis_angle(rotations)
    return {"model": actual_model, "poses": aa, "translations": translations,
            "joints": rest, "parents": parents, "jointNames": names,
            "frameCount": frames, "jointCount": count, "warnings": warnings,
            "rotations": rotations, "rotationsFormat": "quaternion_wxyz",
            "rotationFormat": source, "rootTranslation": translations, "fps": rate,
            "upAxis": up_axis}


def _rest_joints(model):
    """Explicit approximate SMPL Y-up T-pose offsets; no licensed shape data."""
    names, parents = _skeleton(model)
    offsets = np.array((
        (0, .95, 0), (.09, -.02, 0), (-.09, -.02, 0), (0, .11, 0),
        (0, -.42, .01), (0, -.42, .01), (0, .12, 0), (0, -.42, -.01),
        (0, -.42, -.01), (0, .14, 0), (0, -.04, .14), (0, -.04, .14),
        (0, .16, 0), (.08, .10, 0), (-.08, .10, 0), (0, .14, 0),
        (.12, 0, 0), (-.12, 0, 0), (.28, 0, 0), (-.28, 0, 0),
        (.25, 0, 0), (-.25, 0, 0),
    ), dtype=float).tolist()
    if model == "smplx":
        offsets.extend(((0, -.025, .055), (.032, .045, .065), (-.032, .045, .065)))
    for side, sign in (("left", 1), ("right", -1)):
        for finger, spread in zip(_FINGERS, (.025, 0, -.045, -.023, .045)):
            offsets.extend(((sign * (.035 if finger == "thumb" else .06), 0, spread),
                            (sign * .03, 0, .008 if finger == "thumb" else 0),
                            (sign * .023, 0, 0)))
    joints = np.asarray(offsets)
    for i, parent in enumerate(parents):
        if parent >= 0:
            joints[i] += joints[parent]
    return joints


def _bone_layout(joints, parents):
    """Pure head/tail recipe, favoring anatomical continuation over collars."""
    heads = _finite_array(joints, "rest joints")
    if heads.ndim != 2 or heads.shape[1] != 3:
        raise ValueError("rest joints must be (J,3)")
    parents = _validate_parents(parents, len(heads))
    children = [[] for _ in heads]
    for i, parent in enumerate(parents):
        if parent >= 0:
            children[parent].append(i)
    tails = np.empty_like(heads)
    extent = max(float(np.ptp(heads, axis=0).max()), 1e-3)
    for i, child_ids in enumerate(children):
        # The first child is the leg for pelvis, spine for spine3, finger for wrist.
        if child_ids:
            tail = heads[child_ids[0]]
            if i == 0 and len(heads) > 3:
                tail = heads[3]
            elif i == 15:  # head must point upward, not into jaw or eyes
                tail = heads[i] + (heads[i] - heads[parents[i]]) * .65
        elif parents[i] >= 0:
            tail = heads[i] + (heads[i] - heads[parents[i]]) * .6
        else:
            tail = heads[i] + (0, 0, extent * .03)
        if np.linalg.norm(tail - heads[i]) < extent * 1e-6:
            tail = heads[i] + (0, 0, extent * .015)
        tails[i] = tail
    return heads.copy(), tails


def _pose_basis_quaternions(rotations, rest_orientations):
    """Conjugate SMPL local rotations into actual Blender bone rest bases."""
    matrices = _quaternion_to_matrix(rotations)
    bases = _finite_array(rest_orientations, "bone rest orientations")
    if bases.shape != (matrices.shape[-3], 3, 3):
        raise ValueError("bone rest orientations must be (J,3,3)")
    return _continuous_quaternions(_matrix_to_quaternion(np.swapaxes(bases, -1, -2) @ matrices @ bases))


def _solve_motion(motion, bone_scale=1.):
    """Validate normalized motion and solve Z-up rest/rotations/translations."""
    scale = float(bone_scale)
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError("bone_scale must be finite and positive")
    model = motion.get("model", "smplh")
    names, parents = _skeleton(model)
    if motion.get("jointNames") != names or list(motion.get("parents", [])) != parents:
        raise ValueError("motion jointNames/parents must match official " + model + " skeleton")
    if "rotations" in motion:
        if motion.get("rotationsFormat", "quaternion_wxyz") != "quaternion_wxyz":
            raise ValueError("motion rotationsFormat must be quaternion_wxyz")
        rotations = _continuous_quaternions(motion["rotations"])
    else:
        rotations = _axis_angle_to_quaternion(motion["poses"])
    if rotations.ndim != 3 or rotations.shape[1:] != (len(names), 4) or not len(rotations):
        raise ValueError("motion rotations must be (F,J,4) with at least one frame")
    if motion.get("frameCount", len(rotations)) != len(rotations):
        raise ValueError("motion frameCount does not match rotations")
    if motion.get("jointCount", len(names)) != len(names):
        raise ValueError("motion jointCount does not match skeleton")
    translations = _finite_array(motion.get("rootTranslation", motion.get("translations")), "translations")
    if translations.shape != (len(rotations), 3):
        raise ValueError("motion translations frame count must match rotations")
    warnings = list(motion.get("warnings", []))
    rest = motion.get("joints")
    up_axis = motion.get("upAxis", "Y")
    if up_axis not in {"Y", "Z"}:
        raise ValueError("motion upAxis must be 'Y' or 'Z'")
    conversion = _Y_TO_Z if up_axis == "Y" else np.eye(3)
    if rest is None:
        rest = _rest_joints(model)
        # Explicit fallback is authored in Y-up, regardless of file axes.
        rest = rest @ _Y_TO_Z.T
        warnings.append("Using explicit approximate rest offsets; body shape is not inferred from betas/gender")
    else:
        rest = _finite_array(rest, "rest joints")
        if rest.shape != (len(names), 3):
            raise ValueError("motion rest joints must be (J,3)")
        rest = rest @ conversion.T
    rotations = _matrix_to_quaternion(conversion @ _quaternion_to_matrix(rotations) @ conversion.T)
    return {"names": names, "parents": parents, "joints": rest * scale,
            "rotations": _continuous_quaternions(rotations),
            "translations": translations @ conversion.T * scale, "warnings": warnings}


def _pose_hash(matrices):
    """SHA-256 of row-major, round-to-6-decimal, little-endian float64 matrices."""
    values = np.round(_finite_array(matrices, "evaluated bone matrices"), 6)
    values[values == 0] = 0.  # Canonicalize IEEE negative zero after rounding.
    return sha256(values.astype("<f8").tobytes(order="C")).hexdigest()


def _named_pose_hash(names, matrices):
    """Hash matrices in lexicographic bone-name order, independent of RNA order."""
    names = list(names)
    values = _finite_array(matrices, "evaluated bone matrices")
    if values.shape != (len(names), 4, 4) or len(set(names)) != len(names):
        raise ValueError("Pose hashing requires unique bone names and one 4x4 matrix per bone")
    order = sorted(range(len(names)), key=lambda index: names[index])
    return _pose_hash(values[order])


def pose_signature(matrices, *, quantization=1e-6):
    """Create an offline-comparable signature from evaluated WORLD bone matrices.

    matrices is either {bone_name: 4x4 matrix} (sorted lexicographically) or an
    (N,4,4) array already ordered by build's poseHashBoneNames. Return dict keys:
    boneNames (sorted names or None), matrices (unrounded float64 copy),
    quantizedMatrices (rounded to the requested matrix-entry step), quantization.
    Raw matrices are retained so poses_equivalent never suffers bin-boundary
    false negatives from hashing/quantization. Use the mapping form when native
    and imported bone iteration orders differ. No bpy/mathutils is needed.
    This utility intentionally does not alter the frozen three-function __all__.
    """
    step = float(quantization)
    if not np.isfinite(step) or step <= 0:
        raise ValueError("quantization must be finite and positive")
    names = None
    if isinstance(matrices, dict):
        if not matrices or any(not isinstance(name, str) or not name for name in matrices):
            raise ValueError("matrix mapping requires nonempty string bone names")
        names = sorted(matrices)
        matrices = [matrices[name] for name in names]
    values = _finite_array(matrices, "pose matrices")
    if values.ndim != 3 or values.shape[1:] != (4, 4) or not len(values):
        raise ValueError("pose matrices must have nonempty shape (N,4,4)")
    if not np.allclose(values[:, 3, :], [0, 0, 0, 1], atol=1e-9, rtol=0):
        raise ValueError("pose matrices must be homogeneous affine transforms")
    quantized = np.round(values / step) * step
    quantized[quantized == 0] = 0.
    return {"boneNames": names, "matrices": values.copy(),
            "quantizedMatrices": quantized, "quantization": step}


def _pose_rotation_parts(matrices):
    # Polar decomposition strips object/bone scale and tiny export shear. Only
    # orientation and position are compared, matching the GLB contract metrics.
    linear = matrices[:, :3, :3]
    u, singular, vt = np.linalg.svd(linear)
    rotation = u @ vt
    if np.any(singular < 1e-12) or np.any(np.linalg.det(rotation) < 0):
        raise ValueError("pose matrices must have nonsingular, non-reflected rotations")
    return rotation


def poses_equivalent(sig_a, sig_b, *, pos_tol_m=1e-4, rot_tol_deg=0.1):
    """Compare signatures with V8 GLB position/rotation tolerance defaults.

    Return bool: all corresponding WORLD bone origins differ by <= pos_tol_m
    Euclidean metres and all polar-decomposed rotation parts differ by
    <= rot_tol_deg geodesic degrees. Comparison uses UNROUNDED matrices;
    quantizedMatrices/hash equality is never a substitute for tolerance tests.
    Names and counts must match. When boneNames is None both signatures must
    already use the same explicit order. Scale is not a separate error metric.
    """
    position_tolerance, rotation_tolerance = float(pos_tol_m), float(rot_tol_deg)
    if (not np.isfinite(position_tolerance) or position_tolerance < 0
            or not np.isfinite(rotation_tolerance) or rotation_tolerance < 0):
        raise ValueError("pose tolerances must be finite and nonnegative")
    for signature in (sig_a, sig_b):
        if not isinstance(signature, dict) or "matrices" not in signature or "boneNames" not in signature:
            raise ValueError("expected a pose_signature result")
    a = pose_signature(sig_a["matrices"])["matrices"]
    b = pose_signature(sig_b["matrices"])["matrices"]
    if sig_a["boneNames"] != sig_b["boneNames"] or a.shape != b.shape:
        return False
    position_error = np.linalg.norm(a[:, :3, 3] - b[:, :3, 3], axis=-1)
    relative = np.swapaxes(_pose_rotation_parts(a), -1, -2) @ _pose_rotation_parts(b)
    cosine = np.clip((np.trace(relative, axis1=1, axis2=2) - 1) / 2, -1, 1)
    skew = np.stack((relative[:, 2, 1] - relative[:, 1, 2],
                     relative[:, 0, 2] - relative[:, 2, 0],
                     relative[:, 1, 0] - relative[:, 0, 1]), axis=1)
    sine = np.linalg.norm(skew, axis=1) / 2
    rotation_error = np.degrees(np.arctan2(sine, cosine))
    return bool(np.all(position_error <= position_tolerance + 1e-12)
                and np.all(rotation_error <= rotation_tolerance + 1e-10))


def _action_fcurves(action, slot):
    """Read native channels in both layered (4.4+) and legacy Blender Actions."""
    if slot is not None and hasattr(action, "layers"):
        result = []
        for layer in action.layers:
            for strip in layer.strips:
                bag = strip.channelbag(slot)
                if bag is not None:
                    result.extend(bag.fcurves)
        if result:
            return result
    if hasattr(action, "fcurves"):
        return list(action.fcurves)
    raise RuntimeError("Cannot resolve native Action channels for this Blender version")


def build_armature_from_motion(motion, *, fps=30, name="MotionRig", bone_scale=1.0, collection=None):
    """Build a native canonical armature and complete, linear-interpolated Action.

    Contract required keys: armature, action, frameStart, frameEnd, fps,
    boneCount, warnings. Frames are inclusive 1..F; bone_scale scales both rest
    lengths and root translations. fps controls playback (no temporal resampling).
    Diagnostic extension keys: actionName, frameRange, framePoseHashes,
    poseHashBoneNames (the lexicographically sorted canonical bone names).

    Each framePoseHashes entry is SHA-256 of *evaluated world-space* 4x4 bone
    matrices sorted lexicographically by canonical bone name (NOT RNA indices),
    row-major, rounded to 6 decimals, negative zero canonicalized, serialized as
    little-endian float64 (see pure _named_pose_hash and _pose_hash).
    No frame number or timestamp enters the hash. Repeated poses legitimately
    repeat hashes and issue a warning; distinct evaluated poses have distinct
    signatures at this precision. Hashes are measured with scene.frame_set and
    evaluated_get after writing channels, never inferred from source frames.
    Hashes prove intra-instance pose variation ONLY, never cross-format equality:
    native versus GLB reimport comparisons must use pose_signature mappings and
    poses_equivalent (1e-4 m / 0.1 degree defaults), not hash equality.

    Rest joints fall back explicitly to approximate offsets if unavailable.
    SMPL local rotations are conjugated into each bone's actual rest basis.
    keyframe_insert creates channels once; foreach_set writes every frame in
    bulk, supporting legacy and layered Actions. Scene selection/mode/current
    frame are restored; scene playback fps is set to the requested integer fps.
    """
    solved = _solve_motion(motion, bone_scale)
    rate = float(fps)
    if not np.isfinite(rate) or rate <= 0 or not rate.is_integer():
        raise ValueError("fps must be a finite positive integer")
    rate = int(rate)
    if not isinstance(name, str) or not name:
        raise ValueError("name must be a nonempty string")
    import bpy
    from ._context import object_context

    warnings = solved["warnings"]
    if motion.get("fps", rate) != rate:
        warnings.append("Playback fps differs from source fps; frames are preserved without resampling")
    target_collection = bpy.context.collection if collection is None else collection
    if isinstance(target_collection, str):
        target_collection = bpy.data.collections.get(target_collection)
    if target_collection is None or not hasattr(target_collection, "objects"):
        raise ValueError("collection must be a linked Blender Collection or its name")
    names, parents = solved["names"], solved["parents"]
    heads, tails = _bone_layout(solved["joints"], parents)
    data = bpy.data.armatures.new(name + ".Armature")
    armature = bpy.data.objects.new(name, data)
    target_collection.objects.link(armature)
    with object_context([armature], active=armature, mode="EDIT"):
        bones = []
        for i, joint_name in enumerate(names):
            bone = data.edit_bones.new(joint_name)
            bone.head, bone.tail = heads[i].tolist(), tails[i].tolist()
            if parents[i] >= 0:
                bone.parent = bones[parents[i]]
            bone.use_connect = False
            bone.use_deform = True
            bones.append(bone)
    rest_bases = np.array([tuple(tuple(row) for row in data.bones[joint].matrix_local.to_3x3())
                           for joint in names])
    quaternions = _pose_basis_quaternions(solved["rotations"], rest_bases)
    frames = np.arange(1, len(quaternions) + 1, dtype=np.float64)
    channels = {}
    armature.location = solved["translations"][0].tolist()
    armature.keyframe_insert(data_path="location", frame=1, group="RootTranslation")
    for axis in range(3):
        channels[("location", axis)] = solved["translations"][:, axis]
    for i, joint_name in enumerate(names):
        bone = armature.pose.bones[joint_name]
        bone.rotation_mode = "QUATERNION"
        bone.rotation_quaternion = quaternions[0, i].tolist()
        bone.keyframe_insert(data_path="rotation_quaternion", frame=1, group=joint_name)
        path = bone.path_from_id("rotation_quaternion")
        for axis in range(4):
            channels[(path, axis)] = quaternions[:, i, axis]
    animation = armature.animation_data
    action = animation.action
    action.name = name + ".Action"
    written_channels = set()
    for curve in _action_fcurves(action, getattr(animation, "action_slot", None)):
        key = (curve.data_path, curve.array_index)
        if key not in channels:
            continue
        points = curve.keyframe_points
        if len(points) != 1:
            raise RuntimeError("Expected one bootstrap key per new Action channel")
        if len(frames) > 1:
            points.add(len(frames) - 1)
        coordinates = np.column_stack((frames, channels[key])).ravel()
        points.foreach_set("co", coordinates)
        for point in points:
            point.interpolation = "LINEAR"
        curve.update()
        written_channels.add(key)
    if written_channels != set(channels):
        raise RuntimeError("Incomplete native Action: missing " + str(len(set(channels) - written_channels)) + " channels")
    scene = bpy.context.scene
    scene.render.fps, scene.render.fps_base = rate, 1.
    current_frame, subframe = scene.frame_current, scene.frame_subframe
    hashes = []
    try:
        for frame in frames:
            scene.frame_set(int(frame))
            evaluated = armature.evaluated_get(bpy.context.evaluated_depsgraph_get())
            matrices = [tuple(tuple(row) for row in (evaluated.matrix_world @ evaluated.pose.bones[joint].matrix))
                        for joint in names]
            hashes.append(_named_pose_hash(names, matrices))
    finally:
        scene.frame_set(current_frame, subframe=subframe)
    if len(set(hashes)) < len(hashes):
        warnings.append("Some evaluated frame poses repeat at 1e-6 matrix precision; framePoseHashes honestly repeat")
    armature["kit.role"] = "motion_rig"
    armature["kit.motion_model"] = motion["model"]
    return {"armature": armature, "action": action, "frameStart": 1,
            "frameEnd": len(frames), "fps": rate, "boneCount": len(names),
            "warnings": warnings, "framePoseHashes": hashes,
            "actionName": action.name, "frameRange": [1, len(frames)],
            "poseHashBoneNames": sorted(names)}


def _alignment_transform(mesh_bounds, rig_bounds, *, height_normalize=True, clearance=.002):
    """Pure world-space uniform scale plus XY-center/Z-bottom alignment.

    Bounds are [minimum, maximum] vectors. Normalized height is rig height minus
    two clearances, leaving that vertical margin at top and bottom. No guessed
    rotation is applied: external meshes must already be Z-up and face -Y.
    """
    source = _finite_array(mesh_bounds, "mesh bounds")
    target = _finite_array(rig_bounds, "rig bounds")
    if source.shape != (2, 3) or target.shape != (2, 3):
        raise ValueError("mesh/rig bounds must each be (2,3)")
    if np.any(source[1] < source[0]) or np.any(target[1] < target[0]):
        raise ValueError("bounds maxima must not be less than minima")
    gap = float(clearance)
    if not np.isfinite(gap) or gap < 0:
        raise ValueError("clearance must be finite and nonnegative")
    height, target_height = source[1, 2] - source[0, 2], target[1, 2] - target[0, 2]
    if height <= 1e-9 or target_height <= 2 * gap:
        raise ValueError("mesh/rig height must be positive and rig height must exceed twice clearance")
    scale = float((target_height - 2 * gap) / height) if height_normalize else 1.
    source_center = (source[0] + source[1]) / 2
    target_center = (target[0] + target[1]) / 2
    offset = target_center - source_center * scale
    offset[2] = target[0, 2] + gap - source[0, 2] * scale
    matrix = np.eye(4)
    matrix[:3, :3] *= scale
    matrix[:3, 3] = offset
    return matrix, scale, offset


def _mesh_rest_bounds(objects):
    minimum, maximum = np.full(3, np.inf), np.full(3, -np.inf)
    for obj in objects:
        vertices = obj.data.vertices
        if not len(vertices):
            raise ValueError("Mesh '" + obj.name + "' has no vertices")
        coordinates = np.empty(len(vertices) * 3)
        vertices.foreach_get("co", coordinates)
        world = np.asarray(obj.matrix_world, dtype=float)
        points = coordinates.reshape((-1, 3)) @ world[:3, :3].T + world[:3, 3]
        minimum = np.minimum(minimum, points.min(axis=0))
        maximum = np.maximum(maximum, points.max(axis=0))
    return np.stack((minimum, maximum))


def _unweighted_vertices(objects, armature):
    deform = {bone.name for bone in armature.data.bones if bone.use_deform}
    total = 0
    for obj in objects:
        indices = {group.index for group in obj.vertex_groups if group.name in deform}
        for vertex in obj.data.vertices:
            if not any(item.group in indices and np.isfinite(item.weight) and item.weight > 0
                       for item in vertex.groups):
                total += 1
    return total


def align_mesh_to_rig(mesh_objs, armature_obj, *, bind=True, height_normalize=True, clearance=0.002):
    """Align Z-up mesh rest bounds, then reuse clean automatic deform weights.

    Contract required keys: objects, armature, bound, scaleFactor, warnings.
    Diagnostic extension keys: unweightedVertices, boundObjects (object list),
    scaleApplied (same uniform factor), centeredOffset (world translation).
    scaleFactor is applied once across the entire multipart asset. clearance is
    metres at the rig's lower/upper rest bounds; bind=False reports the actual
    unweighted count and never claims success. bind=True requires zero unweighted
    vertices after character.bind_automatic_weights_clean, otherwise raises.
    Alignment uses raw mesh vertices and rest bone heads/tails, not deformed
    frame bounds. The armature's pose_position is restored after rest binding.
    Existing parent-child relationships are preserved during alignment; binding
    uses the existing character helper's ARMATURE_AUTO parenting semantics.
    """
    import bpy
    from mathutils import Matrix
    from ._context import objects_list
    from .character import bind_automatic_weights_clean

    objects = objects_list(mesh_objs)
    if not objects or any(obj.type != "MESH" for obj in objects):
        raise ValueError("mesh_objs must contain at least one mesh object")
    if armature_obj is None or armature_obj.type != "ARMATURE":
        raise ValueError("armature_obj must be an ARMATURE")
    if not len(armature_obj.data.bones):
        raise ValueError("armature_obj must contain bones")
    if len({obj.as_pointer() for obj in objects}) != len(objects):
        raise ValueError("mesh_objs must not contain duplicate objects")
    warnings = []
    points = np.array([tuple(armature_obj.matrix_world @ point)
                       for bone in armature_obj.data.bones for point in (bone.head_local, bone.tail_local)])
    matrix, scale, offset = _alignment_transform(
        _mesh_rest_bounds(objects), np.stack((points.min(axis=0), points.max(axis=0))),
        height_normalize=height_normalize, clearance=clearance)
    transform = Matrix(matrix.tolist())
    original_matrices = {obj: obj.matrix_world.copy() for obj in objects}
    def depth(obj):
        result, parent = 0, obj.parent
        while parent is not None:
            result, parent = result + 1, parent.parent
        return result
    # Snapshot all world matrices first; set parents before children to prevent
    # applying the same scale twice to nested multipart meshes.
    for obj in sorted(objects, key=depth):
        obj.matrix_world = transform @ original_matrices[obj]
        bpy.context.view_layer.update()
    if bind:
        pose_position = armature_obj.data.pose_position
        try:
            armature_obj.data.pose_position = "REST"
            bpy.context.view_layer.update()
            bind_automatic_weights_clean(objects, armature_obj)
        finally:
            armature_obj.data.pose_position = pose_position
            bpy.context.view_layer.update()
    unweighted = _unweighted_vertices(objects, armature_obj)
    if bind and unweighted:
        raise RuntimeError("Automatic binding left " + str(unweighted) + " unweighted vertices")
    if not bind:
        warnings.append("Binding disabled; unweightedVertices reports existing deform weights")
    return {"objects": objects, "armature": armature_obj, "bound": bool(bind),
            "scaleFactor": scale, "warnings": warnings,
            "unweightedVertices": unweighted, "boundObjects": objects if bind else [],
            "scaleApplied": scale, "centeredOffset": offset.tolist()}
