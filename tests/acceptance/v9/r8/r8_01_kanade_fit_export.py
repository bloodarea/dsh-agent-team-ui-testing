"""Export a posed, proportion-fitted Kanade body copy in R7 world space for a line.

Kanade front is -Y, R7 front is +X: apply +90deg around Z, uniform height scale,
then put the trunk median at the target depth. The body pose starts from cleared
pose (the source file carried 90deg shoulder presentation rotations).
No source file is saved or modified.
"""
import argparse
import json
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Matrix


TARGET = {
    "anime": {"zmin": -0.490479, "zmax": 0.486698, "width": 0.429565, "arm_angle": 30.0, "width_scale": 1.1, "arm_depth_shift": 0.0, "global_x_shift": 0.06},
    "real": {"zmin": -0.4072, "zmax": 0.4948, "width": 0.338, "arm_angle": 30.0, "width_scale": 0.75, "arm_depth_shift": -0.015, "arm_radial_scale": 0.7, "arm_length_scale": 1.18, "lower_depth_shift": -0.02, "lower_depth_scale": 0.25},
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--line", choices=["anime", "real"], required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--body-only-nohead", action="store_true")
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    t = TARGET[args.line]
    obj = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]
    arm = bpy.data.objects["Kanade-Original-Skin-Base_arm"]
    arm.data.pose_position = "POSE"
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    # Pose upper arms down/in with mirrored local-X signs (the two bones have
    # mirrored local axes; +X lowers the left arm and raises the right arm).
    ang = t["arm_angle"]
    for name, sign in (("腕.L", 1.0), ("腕.R", -1.0)):
        pb = arm.pose.bones[name]
        pb.rotation_mode = "XYZ"
        e = pb.rotation_euler.copy(); e[0] = sign * np.deg2rad(ang)
        pb.rotation_euler = e
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get(); ev = obj.evaluated_get(deps); em = ev.to_mesh()
    co = np.empty(len(em.vertices) * 3, dtype=np.float32); em.vertices.foreach_get("co", co)
    mw = np.array(ev.matrix_world, dtype=np.float64)
    world = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    # Original face topology (triangles). Evaluated vertex order is unchanged.
    me = obj.data
    starts = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
    totals = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("loop_total", totals)
    loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
    mi = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("material_index", mi)
    if np.all(totals == 3):
        tri = loops[starts[:, None] + np.arange(3)[None, :]]
        tri_mi = mi
    else:
        # Triangulate in-memory (fan per polygon) for export/render; the body
        # candidate .blend itself stays quad-recovered and is never overwritten.
        out_tris = []; out_mats = []
        for pi in range(len(totals)):
            idx = loops[starts[pi]:starts[pi] + int(totals[pi])]
            for k in range(len(idx) - 2):
                out_tris.append((idx[0], idx[k + 1], idx[k + 2])); out_mats.append(mi[pi])
        tri = np.asarray(out_tris, dtype=np.int32); tri_mi = np.asarray(out_mats, dtype=np.int32)
    # Per-vertex arm/hand deform weight (used for arm-only proportion/depth shaping).
    nv = len(me.vertices)
    arm_groups = {g.index for g in obj.vertex_groups if any(tok in g.name for tok in ("腕", "ひじ", "手首", "手捩", "指"))}
    armw_full = np.zeros(nv, dtype=np.float32)
    group_names = [g.name for g in obj.vertex_groups]
    weights_full = np.zeros((nv, len(group_names)), dtype=np.float32)
    for v in me.vertices:
        for ge in v.groups:
            weights_full[v.index, ge.group] = ge.weight
        armw_full[v.index] = float(weights_full[v.index, list(arm_groups)].sum())
    # Vertex groups also contain non-deform helper groups (e.g. mmd_edge_scale,
    # mmd_vertex_order). They are not armature bones and must not take skin-weight
    # slots; keep only groups that correspond to an actual bone.
    bone_names = {b.name for b in arm.data.bones}
    nonbone_columns = [i for i, n in enumerate(group_names) if n not in bone_names]
    if nonbone_columns:
        weights_full[:, nonbone_columns] = 0.0
    world_full = world
    if args.body_only_nohead:
        mats = [s.material.name if s.material else "" for s in obj.material_slots]
        keep_slots = {i for i, n in enumerate(mats) if n in {"Body", "Body2"}}
        tri = tri[np.isin(tri_mi, list(keep_slots))]
        used = np.unique(tri)
        remap = np.full(len(world), -1, dtype=np.int32); remap[used] = np.arange(len(used), dtype=np.int32)
        world = world[used]; tri = remap[tri]; armw = armw_full[used]
        weights_export = weights_full[used]
    else:
        armw = armw_full
        weights_export = weights_full
    zmin, zmax = float(world_full[:, 2].min()), float(world_full[:, 2].max())
    s = (t["zmax"] - t["zmin"]) / (zmax - zmin)
    # Trunk depth centre; arms lowered forward are excluded from this median.
    trunk = world_full[(np.abs(world_full[:, 0]) < 0.12) & (world_full[:, 2] > 0.72) & (world_full[:, 2] < 1.34)]
    ym = float(np.median(trunk[:, 1]))
    tx = -(-ym * s)  # put fitted trunk median x at 0 in R7 coordinates
    tx += t.get("global_x_shift", 0.0)
    ty = 0.0
    tz = t["zmin"] - zmin * s
    fitted = np.column_stack([-world[:, 1] * s + tx, world[:, 0] * s + ty, world[:, 2] * s + tz])
    # Cross-section width shaping relative to the reference garment envelope.
    fitted[:, 1] *= t.get("width_scale", 1.0)
    # Arm-only radial slimming around the posed upper-arm/forearm centre-lines.
    # Unlike global Y scaling this keeps hand/wrist centres and cuff positions,
    # while reducing arm tissue thickness so it lies inside narrow sleeves.
    radial = t.get("arm_radial_scale", 1.0)
    length_scale = t.get("arm_length_scale", 1.0)
    joint_report = {}
    if radial != 1.0 or length_scale != 1.0:
        def xf(pt):
            q = np.asarray(pt, dtype=np.float64)
            return np.array([-q[1] * s + tx, q[0] * s + ty, q[2] * s + tz], dtype=np.float64)
        joints = {}
        for side, bup, blow in (("L", "腕.L", "ひじ.L"), ("R", "腕.R", "ひじ.R")):
            p_shoulder = arm.matrix_world @ arm.pose.bones[bup].head
            p_elbow = arm.matrix_world @ arm.pose.bones[bup].tail
            p_wrist = arm.matrix_world @ arm.pose.bones[blow].tail
            joints[side] = (xf(p_shoulder), xf(p_elbow), xf(p_wrist))
            joint_report[side] = [joints[side][0].tolist(), joints[side][1].tolist(), joints[side][2].tolist()]
        def nearest_on_seg(v, a, b):
            ab = b - a
            d = ab @ ab
            tt = 0.0 if d < 1e-20 else max(0.0, min(1.0, float((v - a) @ ab / d)))
            return a + ab * tt, tt
        aw = armw.astype(np.float64)
        for i in np.where(aw > 0.01)[0].tolist():
            v = fitted[i].copy(); side = "L" if v[1] >= 0 else "R"
            s0, e0, w0 = joints[side]
            c1, t1 = nearest_on_seg(v, s0, e0); c2, t2 = nearest_on_seg(v, e0, w0)
            upper = np.linalg.norm(v - c1) <= np.linalg.norm(v - c2)
            c = c1 if upper else c2
            # Elongate each upper-arm / forearm segment about its own start.
            e1 = s0 + (e0 - s0) * length_scale
            w1 = e1 + (w0 - e0) * length_scale
            cnew = (s0 + (e1 - s0) * t1) if upper else (e1 + (w1 - e1) * t2)
            f = 1.0 - (1.0 - radial) * min(1.0, aw[i])
            vnew = cnew + (v - c) * f
            w = min(1.0, aw[i])
            fitted[i] = v * (1.0 - w) + vnew * w
    arm_shift = t.get("arm_depth_shift", 0.0)
    if arm_shift:
        fitted[:, 0] += armw.astype(np.float64) * arm_shift
    lower_shift = t.get("lower_depth_shift", 0.0)
    if lower_shift:
        factor = np.clip((0.32 - fitted[:, 2]) / 0.07, 0.0, 1.0) * (1.0 - armw.astype(np.float64))
        fitted[:, 0] += factor * lower_shift
    lower_scale = t.get("lower_depth_scale", 1.0)
    if lower_scale != 1.0:
        factor = np.clip((0.32 - fitted[:, 2]) / 0.07, 0.0, 1.0) * (1.0 - armw.astype(np.float64))
        fitted[:, 0] *= 1.0 - (1.0 - lower_scale) * factor
    # Report residual arm span after fit.
    xspan = (fitted[:, 1].max() - fitted[:, 1].min())
    report = {"line": args.line, "source": bpy.data.filepath, "armAngleDeg": ang,
              "bodyOnlyNoHead": bool(args.body_only_nohead),
              "scale": float(s), "shift": [float(tx), ty, float(tz)],
              "target": t, "kanadePosedHeight": zmax - zmin,
              "fittedBoundsMin": fitted.min(0).tolist(), "fittedBoundsMax": fitted.max(0).tolist(),
              "fittedWidthY": float(xspan), "fittedTrunkMedianOldY": ym,
              "armDepthShift": arm_shift, "armWeightOverHalfVertices": int((armw > 0.5).sum()),
              "armRadialScale": radial, "armJointPositionsFitted": joint_report,
              "armLengthScale": length_scale,
              "lowerDepthShift": lower_shift,
              "lowerDepthScale": lower_scale,
              "fittedVertices": int(len(fitted)), "fittedTriangles": int(len(tri))}
    report["exportedWeightGroups"] = len(group_names)
    report["nonBoneWeightColumnsZeroed"] = nonbone_columns
    report["verticesWithDeformWeights"] = int((weights_export.sum(axis=1) > 1e-6).sum())
    report["maxWeightInfluencesPerVertex"] = int((weights_export > 1e-6).sum(axis=1).max())
    # Keep a direct binding-friendly copy: max 4 influences per vertex, normalized.
    if weights_export.shape[1] > 4:
        rows = np.arange(weights_export.shape[0])[:, None]
        drop = np.argsort(weights_export, axis=1)[:, :-4]
        weights_export[rows, drop] = 0.0
        tot = weights_export.sum(axis=1, keepdims=True)
        weights_export /= np.where(tot > 1e-12, tot, 1.0)
    report["exportedMaxInfluencesAfterTop4"] = int((weights_export > 1e-6).sum(axis=1).max())
    np.savez_compressed(out / f"kanade_fitted_{args.line}.npz", vertices=fitted.astype(np.float32),
                        triangles=tri.astype(np.int32), armWeight=armw.astype(np.float32),
                        weights=weights_export, weightGroupNames=np.array(group_names))
    (out / f"kanade_fitted_{args.line}.json").write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")
    ev.to_mesh_clear()
    print("FITTED_BODY_EXPORT", json.dumps(report, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
