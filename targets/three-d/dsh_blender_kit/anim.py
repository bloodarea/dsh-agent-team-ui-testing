"""Keyframed animation helpers and deterministic world-space pose sampling."""

from math import isfinite, radians

MAX_SAMPLE_FRAMES = 1000
MAX_TURNTABLE_FRAMES = 10_000


def _frame(value, name="frame"):
    result = int(value)
    if result != value:
        raise ValueError(name + " must be an integer frame")
    return result


def _euler_degrees(values, name):
    if len(values) != 3:
        raise ValueError(name + " must contain three degrees values")
    result = tuple(float(v) for v in values)
    if not all(isfinite(v) for v in result):
        raise ValueError(name + " values must be finite")
    return tuple(radians(v) for v in result)


def _vector3(values, name):
    if len(values) != 3:
        raise ValueError(name + " must contain three finite values")
    result = tuple(float(v) for v in values)
    if not all(isfinite(v) for v in result):
        raise ValueError(name + " values must be finite")
    return result


def set_pose_bone_rotation(armature, bone_name, euler_deg, frame):
    """Set a named pose bone's Euler rotation in degrees and key it at frame."""
    import bpy

    if getattr(armature, "type", None) != "ARMATURE":
        raise ValueError("armature must be an armature object")
    if not isinstance(bone_name, str) or not bone_name:
        raise ValueError("bone_name must be a non-empty string")
    frame = _frame(frame)
    rotation = _euler_degrees(euler_deg, "euler_deg")
    pose_bone = armature.pose.bones.get(bone_name)
    if pose_bone is None:
        raise ValueError("Pose bone does not exist: " + bone_name)
    bpy.context.scene.frame_set(frame)
    pose_bone.rotation_mode = "XYZ"
    pose_bone.rotation_euler = rotation
    pose_bone.keyframe_insert(data_path="rotation_euler", frame=frame, group=bone_name)
    return pose_bone


def keyframe_object_transform(obj, frame, location=None, rotation_euler=None):
    """Set optional XYZ location/degree rotation and insert transform keys."""
    if location is None and rotation_euler is None:
        raise ValueError("At least one of location or rotation_euler is required")
    import bpy

    frame = _frame(frame)
    bpy.context.scene.frame_set(frame)
    if location is not None:
        obj.location = _vector3(location, "location")
    if rotation_euler is not None:
        obj.rotation_mode = "XYZ"
        obj.rotation_euler = _euler_degrees(rotation_euler, "rotation_euler")
    keyed = []
    if location is not None:
        obj.keyframe_insert(data_path="location", frame=frame)
        keyed.append("location")
    if rotation_euler is not None:
        obj.keyframe_insert(data_path="rotation_euler", frame=frame)
        keyed.append("rotation_euler")
    return {"object": obj, "frame": frame, "keyed": keyed}


def create_turntable_camera(target_obj, radius, height, frames=120):
    """Create a camera orbiting a target through one full revolution."""
    import bpy
    from math import cos, sin
    from mathutils import Vector

    radius, height = float(radius), float(height)
    if not isfinite(radius) or radius <= 0 or not isfinite(height):
        raise ValueError("radius must be positive and height must be finite")
    frames = _frame(frames, "frames")
    if frames < 2 or frames > MAX_TURNTABLE_FRAMES:
        raise ValueError("frames must be between 2 and " + str(MAX_TURNTABLE_FRAMES))
    if target_obj is None or not hasattr(target_obj, "matrix_world"):
        raise ValueError("target_obj must be a scene object")

    scene = bpy.context.scene
    origin = target_obj.matrix_world.translation.copy()
    camera_data = bpy.data.cameras.new("DSH Turntable Camera")
    camera = bpy.data.objects.new("DSH Turntable Camera", camera_data)
    scene.collection.objects.link(camera)
    constraint = camera.constraints.new(type="TRACK_TO")
    constraint.target = target_obj
    constraint.track_axis = "TRACK_NEGATIVE_Z"
    constraint.up_axis = "UP_Y"
    first_frame = scene.frame_current
    try:
        for index in range(frames):
            phase = 2.0 * 3.141592653589793 * index / (frames - 1)
            camera.location = Vector((origin.x + radius, origin.y, origin.z + height))
            camera.location.x = origin.x + radius * cos(phase)
            camera.location.y = origin.y + radius * sin(phase)
            camera.location.z = origin.z + height
            scene.frame_set(first_frame + index)
            camera.keyframe_insert(data_path="location", frame=first_frame + index)
    except Exception:
        scene.collection.objects.unlink(camera)
        bpy.data.objects.remove(camera, do_unlink=True)
        bpy.data.cameras.remove(camera_data, do_unlink=True)
        raise
    return camera


def _matrix_values(matrix):
    return tuple(tuple(float(matrix[row][column]) for column in range(4)) for row in range(4))


def _distance3(a, b):
    return sum((a[i] - b[i]) ** 2 for i in range(3)) ** 0.5


def sample_pose_frames(frames):
    """Sample all pose-bone world transforms and deltas at requested scene frames.

    Returns ``{"frames": [{"frame", "armatures", "worldTransformDelta"}],
    "sampledFrames", "restoredFrame"}``. Each bone entry carries a 4x4 world
    matrix and location/rotation deltas versus its previous requested sample.
    The scene frame is restored even when sampling fails.
    """
    import bpy

    requested = [_frame(value) for value in frames]
    if not requested:
        raise ValueError("frames must contain at least one frame")
    if len(requested) > MAX_SAMPLE_FRAMES:
        raise ValueError("frames exceeds the sampling limit of " + str(MAX_SAMPLE_FRAMES))
    if len(set(requested)) != len(requested):
        raise ValueError("frames must not contain duplicates")
    scene = bpy.context.scene
    original_frame = scene.frame_current
    previous = {}
    samples = []
    try:
        for frame in requested:
            scene.frame_set(frame)
            bpy.context.view_layer.update()
            depsgraph = bpy.context.evaluated_depsgraph_get()
            object_samples = []
            evaluated_objects = {}
            total_delta = 0.0
            for obj in scene.objects:
                evaluated_obj = obj.evaluated_get(depsgraph)
                evaluated_objects[obj.name] = evaluated_obj
                matrix = evaluated_obj.matrix_world
                values = _matrix_values(matrix)
                location = tuple(float(v) for v in matrix.translation)
                previous_key = (obj.name, None)
                prior = previous.get(previous_key)
                if prior is None:
                    location_delta = 0.0
                    rotation_delta = 0.0
                else:
                    location_delta = _distance3(location, prior[0])
                    rotation_delta = sum(abs(values[r][c] - prior[1][r][c])
                                         for r in range(3) for c in range(3))
                    total_delta += location_delta + rotation_delta
                previous[previous_key] = (location, values)
                object_samples.append({"object": obj.name, "worldMatrix": values,
                                       "worldLocation": location, "locationDelta": location_delta,
                                       "rotationMatrixDelta": rotation_delta})
            armatures = []
            for armature in scene.objects:
                if armature.type != "ARMATURE" or not armature.pose:
                    continue
                evaluated = evaluated_objects[armature.name]
                bones = []
                for pose_bone in evaluated.pose.bones:
                    matrix = evaluated.matrix_world @ pose_bone.matrix
                    values = _matrix_values(matrix)
                    location = tuple(float(v) for v in matrix.translation)
                    previous_key = (armature.name, pose_bone.name)
                    prior = previous.get(previous_key)
                    if prior is None:
                        location_delta = 0.0
                        rotation_delta = 0.0
                    else:
                        location_delta = _distance3(location, prior[0])
                        rotation_delta = sum(abs(values[r][c] - prior[1][r][c])
                                             for r in range(3) for c in range(3))
                        total_delta += location_delta + rotation_delta
                    previous[previous_key] = (location, values)
                    bones.append({"name": pose_bone.name, "worldMatrix": values,
                                  "worldLocation": location, "locationDelta": location_delta,
                                  "rotationMatrixDelta": rotation_delta})
                armatures.append({"object": armature.name, "bones": bones})
            samples.append({"frame": frame, "objects": object_samples,
                            "armatures": armatures, "worldTransformDelta": total_delta})
    finally:
        scene.frame_set(original_frame)
        bpy.context.view_layer.update()
    return {"frames": samples, "sampledFrames": requested, "restoredFrame": original_frame}
