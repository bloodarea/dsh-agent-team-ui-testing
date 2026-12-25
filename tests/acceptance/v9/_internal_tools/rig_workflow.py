"""V9 internal rig workflow: weight diffusion, garment copy, pose aiming, readings.

Extracted from tests/acceptance/v9/modeling/rig_character.py during R4-05 so the
same code path is reused by both character targets (realistic / anime) and by
future roles. Internal only: no public tool/op/UI contract is changed.
"""
import math

import bpy
import bmesh
from mathutils import Vector, Quaternion
import dsh_blender_kit as kit


def max_influences(obj):
    """Largest number of non-zero bone influences over the mesh vertices."""
    return max((sum(1 for g in v.groups if g.weight > 1e-6) for v in obj.data.vertices), default=0)


def aim_bone(rig, name, direction, frame):
    """Point a bone along an armature-space direction and key it at frame."""
    scene = bpy.context.scene
    scene.frame_set(frame)
    bpy.context.view_layer.update()
    pb = rig.pose.bones[name]
    target = Vector(direction)
    if not all(math.isfinite(c) for c in target) or target.length < 1e-9:
        raise ValueError('direction must be finite and non-zero')
    target = target.normalized()
    rest = pb.bone.matrix_local.to_3x3().normalized()
    if pb.parent:
        parent_rest = pb.parent.bone.matrix_local.to_3x3().normalized()
        parent_pose = pb.parent.matrix.to_3x3().normalized()
        basis = parent_pose @ parent_rest.inverted() @ rest
    else:
        basis = rest
    local_target = basis.inverted() @ target
    q = Vector((0, 1, 0)).rotation_difference(local_target)
    pb.rotation_mode = 'QUATERNION'
    pb.rotation_quaternion = q
    pb.keyframe_insert(data_path='rotation_quaternion', frame=frame)
    bpy.context.view_layer.update()


def measure_pose(rig, frame):
    """World-space landmarks + joint readings for one pose frame."""
    scene = bpy.context.scene
    scene.frame_set(frame)
    bpy.context.view_layer.update()
    ev = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
    M = ev.matrix_world

    def head(name):
        return M @ ev.pose.bones[name].head

    S, E, W = head('upper_arm.L'), head('forearm.L'), head('hand.L')
    sl, sr, hl, hr = head('upper_arm.L'), head('upper_arm.R'), head('thigh.L'), head('thigh.R')
    up = E - S
    fore = W - E
    elev = math.degrees(math.atan2(up.z, math.hypot(up.x, up.y)))
    bend = math.degrees(up.angle(fore)) if up.length and fore.length else None

    def yaw(a, b):
        v = b - a
        return math.degrees(math.atan2(v.y, v.x))

    shoulder_yaw = yaw(sr, sl)
    hip_yaw = yaw(hr, hl)
    return {'frame': frame,
            'shoulder': [round(c, 5) for c in S], 'elbow': [round(c, 5) for c in E],
            'wrist': [round(c, 5) for c in W],
            'upperArmElevationDeg': round(elev, 1),
            'elbowBendDeg': None if bend is None else round(bend, 1),
            'shoulderYawDeg': round(shoulder_yaw, 1), 'hipYawDeg': round(hip_yaw, 1),
            'torsoTwistDeg': round(shoulder_yaw - hip_yaw, 1),
            'wristAboveShoulder': round(W.z - S.z, 4)}


def offset_garment(body, rig, thickness=0.008, z0=0.86, z1=1.30, x_max=0.17,
                   name='RigCardigan'):
    """Normal-offset copy of the body's torso band with the body's own weights.

    Torso band only (|x| < x_max excludes the shoulder/arm transition): a band
    that spans the shoulder joint collapses at raise_arm under the body's own
    weights (measured 0.053 area ratio in v2), so the sample is scoped to the
    torso and that boundary is recorded instead of hidden.
    """
    bm = bmesh.new()
    bm.from_mesh(body.data)
    bm.faces.ensure_lookup_table()
    bm.normal_update()
    chosen = [f for f in bm.faces
              if z0 <= f.calc_center_median().z <= z1
              and all(abs(v.co.x) < x_max for v in f.verts)]
    if not chosen:
        raise RuntimeError('garment band selected no faces')
    new_bm = bmesh.new()
    vmap = {}
    for f in chosen:
        verts = []
        for v in f.verts:
            nv = vmap.get(v.index)
            if nv is None:
                nv = new_bm.verts.new(v.co + v.normal * thickness)
                vmap[v.index] = nv
            verts.append(nv)
        new_bm.faces.new(verts)
    new_bm.normal_update()
    new_bm.verts.index_update()
    pairs = [(old, nv.index) for old, nv in vmap.items()]
    me = bpy.data.meshes.new(name + 'Mesh')
    new_bm.to_mesh(me)
    new_bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(obj)
    # copy vertex weights from the body vertex each new vertex came from
    weights = {v.index: [(g.group, float(g.weight)) for g in v.groups]
               for v in body.data.vertices}
    for old_index, new_index in pairs:
        for group_index, weight in weights.get(old_index, []):
            if weight <= 1e-6:
                continue
            grp = obj.vertex_groups.get(body.vertex_groups[group_index].name)
            if grp is None:
                grp = obj.vertex_groups.new(name=body.vertex_groups[group_index].name)
            grp.add([new_index], weight, 'REPLACE')
    obj.data.materials.append(kit.material.pbr_fabric(
        name=name + 'Mat', base_color=(.16, .045, .055), roughness=.82))
    mod = obj.modifiers.new('Armature', 'ARMATURE')
    mod.object = rig
    # bind_automatic_weights_clean() parents the body to the armature; the
    # garment must follow the same object transform or whole-body turns rip it.
    obj.parent = rig
    obj.matrix_parent_inverse.identity()
    same = all(
        sorted((body.vertex_groups[g.group].name, round(g.weight, 6)) for g in body.data.vertices[old].groups) ==
        sorted((obj.vertex_groups[g.group].name, round(g.weight, 6)) for g in obj.data.vertices[new].groups)
        for old, new in pairs)
    bm.free()
    return obj, len(chosen), len(me.vertices), same


def smooth_weights(obj, iterations=3, factor=0.5):
    """Laplacian diffusion of bone weights over mesh edges (reduces joint pinch)."""
    if not isinstance(iterations, int) or iterations < 0:
        raise ValueError('iterations must be a non-negative integer')
    if not (0.0 <= factor <= 1.0):
        raise ValueError('factor must be within [0, 1]')
    me = obj.data
    n = len(me.vertices)
    nbrs = [[] for _ in range(n)]
    for e in me.edges:
        a, b = e.vertices
        nbrs[a].append(b)
        nbrs[b].append(a)
    W = [dict() for _ in range(n)]
    for v in me.vertices:
        for g in v.groups:
            if g.weight > 0:
                W[v.index][g.group] = g.weight
    for _ in range(iterations):
        W2 = []
        for i in range(n):
            keys = set(W[i])
            for j in nbrs[i]:
                keys |= set(W[j])
            d = {}
            for k in keys:
                avg = sum(W[j].get(k, 0.0) for j in nbrs[i]) / max(1, len(nbrs[i]))
                val = (1 - factor) * W[i].get(k, 0.0) + factor * avg
                if val > 1e-4:
                    d[k] = val
            s = sum(d.values()) or 1.0
            W2.append({k: v / s for k, v in d.items()})
        W = W2
    for g in obj.vertex_groups:
        g.remove(list(range(n)))
    for i in range(n):
        for k, val in W[i].items():
            obj.vertex_groups[k].add([i], val, 'REPLACE')
    return iterations, factor


def limit_influences(obj, limit=4):
    """Keep the strongest weights only; glTF stores at most 4 per vertex."""
    if not isinstance(limit, int) or limit < 1:
        raise ValueError('limit must be a positive integer')
    for v in obj.data.vertices:
        items = sorted(((g.group, g.weight) for g in v.groups if g.weight > 1e-6),
                       key=lambda t: -t[1])
        keep, drop = items[:limit], items[limit:]
        total = sum(w for _, w in keep) or 1.0
        for gi, w in keep:
            obj.vertex_groups[gi].add([v.index], w / total, 'REPLACE')
        for gi, _ in drop:
            obj.vertex_groups[gi].remove([v.index])
