"""In-memory pose probe on the supplied Kanade base: native MMD rig, no save."""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Matrix


SKIN = {"Body", "Body2", "Head"}


def eval_coords(mesh_obj):
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    ev = mesh_obj.evaluated_get(deps)
    me = ev.to_mesh()
    co = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    mw = np.array(ev.matrix_world, dtype=np.float64)
    world = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    ev.to_mesh_clear()
    return world


def face_geometry(v, tri):
    a, b, c = v[tri[:, 0]], v[tri[:, 1]], v[tri[:, 2]]
    cross = np.cross(b - a, c - a)
    area = np.linalg.norm(cross, axis=1) * 0.5
    normal = cross / np.maximum(np.linalg.norm(cross, axis=1, keepdims=True), 1e-20)
    return area, normal


def pose_bone_rotation(arm_obj, bone_name, axis, angle_deg):
    pb = arm_obj.pose.bones[bone_name]
    old_mode = pb.rotation_mode
    old_basis = pb.matrix_basis.copy()
    pb.rotation_mode = "XYZ"
    eul = pb.rotation_euler.copy()
    vals = {"X": [angle_deg, 0, 0], "Y": [0, angle_deg, 0], "Z": [0, 0, angle_deg]}
    # Increment on top of the imported pose's existing local Euler rotation.
    eul = [math.radians(a + b) for a, b in zip(eul, vals[axis])]
    return pb, old_mode, old_basis, eul


def restore(pb, old_mode, old_basis):
    pb.rotation_mode = old_mode
    pb.matrix_basis = old_basis


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    mesh_obj = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]
    arm_obj = bpy.data.objects["Kanade-Original-Skin-Base_arm"]
    arm_obj.data.pose_position = "POSE"
    # The supplied blend is saved with both shoulder bones rotated ~90 degrees.
    # Clear that saved presentation pose so every test starts from the same neutral rig.
    for pb in arm_obj.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    me = mesh_obj.data
    mats = [s.material.name if s.material else "" for s in mesh_obj.material_slots]
    skin_slots = [i for i, n in enumerate(mats) if n in SKIN]
    starts = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
    totals = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("loop_total", totals)
    loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
    mi = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("material_index", mi)
    tri_all = loops[starts[:, None] + np.arange(3)[None, :]]
    skin_faces = np.isin(mi, skin_slots)
    tri = tri_all[skin_faces]
    used = np.unique(tri)
    base = eval_coords(mesh_obj)
    area0, norm0 = face_geometry(base, tri)
    report = {"source": bpy.data.filepath, "bones": len(arm_obj.data.bones),
              "skinMaterials": [mats[i] for i in skin_slots], "skinTriangles": int(len(tri)),
              "skinUsedVertices": int(len(used)), "tests": []}

    candidates = [
        ("upperarm_L_X_p30", "腕.L", "X", 30, []),
        ("upperarm_L_Y_p30", "腕.L", "Y", 30, []),
        ("upperarm_L_Z_p30", "腕.L", "Z", 30, []),
        ("upperarm_L_Z_p45", "腕.L", "Z", 45, []),
        ("upperarm_L_Z_p60", "腕.L", "Z", 60, []),
        ("upperarm_L_Z_p75", "腕.L", "Z", 75, []),
        ("upperarm_R_Z_m45", "腕.R", "Z", -45, []),
        ("upperarm_R_Z_m60", "腕.R", "Z", -60, []),
        ("upperarm_R_Z_m75", "腕.R", "Z", -75, []),
        ("upperarm_R_Z_p45", "腕.R", "Z", 45, []),
        ("upperarm_R_Z_p60", "腕.R", "Z", 60, []),
        ("upperarm_R_Z_p75", "腕.R", "Z", 75, []),
        ("elbow_L_X_p60", "ひじ.L", "X", 60, []),
        ("elbow_L_X_m60", "ひじ.L", "X", -60, []),
        ("elbow_R_X_p60", "ひじ.R", "X", 60, []),
        ("knee_L_X_p60", "ひざ.L", "X", 60, []),
        ("knee_L_X_m60", "ひざ.L", "X", -60, []),
        ("knee_R_X_p60", "ひざ.R", "X", 60, []),
        ("kneeD_L_X_p60", "ひざD.L", "X", 60, []),
        ("kneeD_L_X_m60", "ひざD.L", "X", -60, []),
        ("hipD_L_X_p45", "足D.L", "X", 45, []),
        ("hipD_L_X_m45", "足D.L", "X", -45, []),
        ("footD_L_X_p30", "足首D.L", "X", 30, []),
        ("head_Z_p25", "頭", "Z", 25, []),
        ("head_Y_p20", "頭", "Y", 20, []),
        ("hip_L_X_p45", "足.L", "X", 45, []),
        ("shoulder_L_Z_p20", "肩.L", "Z", 20, []),
    ]
    for bone, stem in (("ひじ.L", "elbow_L"), ("ひじ.R", "elbow_R")):
        for axis in ("Y", "Z"):
            for deg in (30, 60, -30, -60):
                candidates.append((f"{stem}_{axis}_{deg:+d}", bone, axis, deg, []))
    for bone, stem, angs in (("ひざD.L", "kneeD_L", (30, -30, 45, -45)), ("足D.L", "hipD_L", (30, -30, 45, -45))):
        for axis in ("Y", "Z"):
            for deg in angs:
                candidates.append((f"{stem}_{axis}_{deg:+d}", bone, axis, deg, []))
    for label, bone, axis, deg, _ in candidates:
        if bone not in arm_obj.pose.bones:
            report["tests"].append({"label": label, "error": "bone missing"})
            continue
        pb, mode, old_basis, eul = pose_bone_rotation(arm_obj, bone, axis, deg)
        pb.rotation_euler = eul
        try:
            posed = eval_coords(mesh_obj)
            d = np.linalg.norm(posed[used] - base[used], axis=1)
            area1, norm1 = face_geometry(posed, tri)
            dot = np.einsum("ij,ij->i", norm0, norm1)
            ratio = area1 / np.maximum(area0, 1e-24)
            # Ignore sliver/degenerate source triangles when counting normal flips.
            solid = area0 > 1e-9
            moved = d > 1e-3
            row = {"label": label, "bone": bone, "axis": axis, "angleDeg": deg,
                   "movedVerticesOver1mm": int(moved.sum()), "movedPct": float(moved.mean() * 100),
                   "displacementMaxM": float(d.max()), "displacementP50MovedM": float(np.median(d[moved])) if moved.any() else 0.0,
                   "dispP95M": float(np.percentile(d, 95)),
                   "boundsMin": posed[used].min(0).tolist(), "boundsMax": posed[used].max(0).tolist(),
                   "triangleNormalDotLt0": int((dot < 0).sum()),
                   "triangleNormalDotLt0_2": int((dot < 0.2).sum()),
                   "solidTriangles": int(solid.sum()),
                   "solidNormalDotLt0": int(((dot < 0) & solid).sum()),
                   "solidNormalDotLt0_2": int(((dot < 0.2) & solid).sum()),
                   "areaRatioLt0_2": int((ratio < 0.2).sum()), "areaRatioMax": float(ratio.max()),
                   "areaRatioMin": float(ratio.min()),
                   "solidAreaRatioLt0_2": int(((ratio < 0.2) & solid).sum())}
            report["tests"].append(row)
            print("POSE", json.dumps(row), flush=True)
        finally:
            restore(pb, mode, old_basis)
    (out / "deform-probe.json").write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")
    print("KANADE_DEFORM_WRITTEN", flush=True)


if __name__ == "__main__":
    main()
