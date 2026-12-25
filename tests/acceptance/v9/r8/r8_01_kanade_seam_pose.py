"""Measure whether coincident skin rows with different weights split under selected poses."""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Matrix


SKIN = {"Body", "Body2", "Head"}
POSES = [
    ("upperarm_L_Z_30", "腕.L", "Z", 30),
    ("upperarm_L_X_30", "腕.L", "X", 30),
    ("upperarm_L_Y_30", "腕.L", "Y", 30),
    ("shoulder_L_Z_20", "肩.L", "Z", 20),
    ("shoulder_L_Z_5", "肩.L", "Z", 5),
    ("elbow_L_Z_m30", "ひじ.L", "Z", -30),
    ("elbow_L_Z_m60", "ひじ.L", "Z", -60),
    ("kneeD_L_Z_30", "ひざD.L", "Z", 30),
    ("hipD_L_Y_30", "足D.L", "Y", 30),
    ("hipD_L_Z_30", "足D.L", "Z", 30),
    ("head_Z_25", "頭", "Z", 25),
]


def eval_world(obj):
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(deps)
    em = ev.to_mesh()
    co = np.empty(len(em.vertices) * 3, dtype=np.float32); em.vertices.foreach_get("co", co)
    mw = np.array(ev.matrix_world, dtype=np.float64)
    p = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    ev.to_mesh_clear()
    return p


def apply(arm, name, axis, deg):
    pb = arm.pose.bones[name]
    old_mode = pb.rotation_mode
    old_basis = pb.matrix_basis.copy()
    pb.rotation_mode = "XYZ"
    e = pb.rotation_euler.copy()
    idx = {"X": 0, "Y": 1, "Z": 2}[axis]
    e[idx] = math.radians(math.degrees(e[idx]) + deg)
    pb.rotation_euler = e
    return pb, old_mode, old_basis


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    obj = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]
    arm = bpy.data.objects["Kanade-Original-Skin-Base_arm"]
    arm.data.pose_position = "POSE"
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    me = obj.data
    nv = len(me.vertices)
    co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    mw = np.array(obj.matrix_world, dtype=np.float64)
    p = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    mats = [s.material.name if s.material else "" for s in obj.material_slots]
    skin_slots = {i for i, n in enumerate(mats) if n in SKIN}
    loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
    starts = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
    mi = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("material_index", mi)
    tri = loops[starts[:, None] + np.arange(3)[None, :]][np.isin(mi, list(skin_slots))]
    used = np.unique(tri)
    _, weld = np.unique(np.round(p, 6), axis=0, return_inverse=True)
    groups = {}
    for vid in used.tolist():
        groups.setdefault(int(weld[vid]), []).append(vid)
    groups = {k: ids for k, ids in groups.items() if len(ids) > 1}
    # Material at each raw vertex (first skin triangle using it); for diagnostics only.
    vmat = {}
    for f, face in zip(np.where(np.isin(mi, list(skin_slots)))[0], tri):
        for vid in face.tolist():
            vmat[vid] = mats[int(mi[f])]
    gnames = [g.name for g in obj.vertex_groups]
    deform_names = {b.name for b in arm.data.bones if b.use_deform}
    def wkey(vid):
        # Ignore MMD helper attributes stored as vertex groups (mmd_vertex_order etc.);
        # only real deform-bone weights can make coincident rows separate in a pose.
        return tuple(sorted((gnames[ge.group], round(ge.weight, 5)) for ge in me.vertices[vid].groups
                            if ge.weight > 1e-6 and gnames[ge.group] in deform_names))
    baseline = eval_world(obj)
    report = {"source": bpy.data.filepath, "duplicateGroupsAmongSkin": len(groups),
              "rowsInDuplicateGroups": sum(len(x) for x in groups.values()),
              "weightMismatchGroups": sum(len({wkey(i) for i in ids}) > 1 for ids in groups.values()),
              "tests": [], "groupExamples": []}
    # A few highest-weight-disparity seam groups.
    def wdiff(ids):
        ds = [dict(wkey(i)) for i in ids]
        keys = set().union(*[d.keys() for d in ds])
        return max((max(d.get(k, 0) for d in ds) - min(d.get(k, 0) for d in ds)) for k in keys)
    for k, ids in sorted(groups.items(), key=lambda kv: -wdiff(kv[1]))[:12]:
        if wdiff(ids) < 0.05:
            continue
        report["groupExamples"].append({"position": baseline[ids[0]].tolist(),
                                        "materials": sorted({vmat.get(i) for i in ids}),
                                        "maxWeightDiff": wdiff(ids),
                                        "weights": [dict(wkey(i)) for i in ids]})
    for label, bone, axis, deg in POSES:
        if bone not in arm.pose.bones:
            report["tests"].append({"label": label, "error": "bone missing"}); continue
        pb, mode, old = apply(arm, bone, axis, deg)
        try:
            posed = eval_world(obj)
            gaps = []
            worst = []
            for k, ids in groups.items():
                q = posed[ids]
                gap = float(np.linalg.norm(q - q[0], axis=1).max())
                gaps.append(gap)
                if gap > 1e-3:
                    worst.append((gap, ids))
            gaps = np.array(gaps) if gaps else np.zeros(0)
            worst.sort(key=lambda x: -x[0])
            report["tests"].append({"label": label, "bone": bone, "axis": axis, "angleDeg": deg,
                                    "maxSeamGapM": float(gaps.max()) if len(gaps) else 0.0,
                                    "seamGroupsGapOver1mm": int((gaps > 1e-3).sum()),
                                    "seamGroupsGapOver5mm": int((gaps > 5e-3).sum()),
                                    "seamGroupsGapOver20mm": int((gaps > 2e-2).sum()),
                                    "worst": [{"position": baseline[ids[0]].tolist(),
                                               "materials": sorted({vmat.get(i) for i in ids}),
                                               "gapM": gap} for gap, ids in worst[:8]]})
            print("SEAM_POSE", label, "maxGapM", report["tests"][-1]["maxSeamGapM"],
                  ">1mm", report["tests"][-1]["seamGroupsGapOver1mm"],
                  ">20mm", report["tests"][-1]["seamGroupsGapOver20mm"], flush=True)
        finally:
            pb.rotation_mode = mode
            pb.matrix_basis = old
    (out / "seam-pose.json").write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")


if __name__ == "__main__":
    main()
