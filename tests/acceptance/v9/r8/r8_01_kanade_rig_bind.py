"""Inspect which supplied Kanade bones carry the body skin weights and constraints."""
import argparse
import json
from pathlib import Path
import sys

import bpy
import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out)
    mesh_obj = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]
    arm_obj = bpy.data.objects["Kanade-Original-Skin-Base_arm"]
    me = mesh_obj.data
    mats = [s.material.name if s.material else "" for s in mesh_obj.material_slots]
    skin = {i for i, n in enumerate(mats) if n in {"Body", "Body2", "Head"}}
    mi = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("material_index", mi)
    loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
    starts = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
    tri = loops[starts[:, None] + np.arange(3)[None, :]]
    used_ids = np.unique(tri[np.isin(mi, list(skin))])
    gnames = [g.name for g in mesh_obj.vertex_groups]
    weight_by_group = np.zeros(len(gnames), dtype=np.float64)
    verts_by_group = np.zeros(len(gnames), dtype=np.int64)
    for vid in used_ids.tolist():
        for ge in me.vertices[vid].groups:
            if ge.weight > 1e-7:
                weight_by_group[ge.group] += ge.weight
                verts_by_group[ge.group] += 1
    order = np.argsort(-weight_by_group)
    groups = [{"group": gnames[i], "sumWeight": float(weight_by_group[i]), "vertices": int(verts_by_group[i]),
               "hasBone": bool(arm_obj.data.bones.get(gnames[i]) is not None),
               "useDeform": bool(arm_obj.data.bones[gnames[i]].use_deform) if gnames[i] in arm_obj.data.bones else None}
              for i in order if weight_by_group[i] > 0]
    bones_report = {}
    for name in ["足.L", "足.R", "ひざ.L", "ひざ.R", "足首.L", "足首.R", "足D.L", "足D.R",
                 "ひざD.L", "ひざD.R", "足首D.L", "足首D.R", "上半身", "上半身2", "腕.L", "腕.R",
                 "ひじ.L", "ひじ.R", "肩.L", "肩.R", "首", "頭"]:
        b = arm_obj.data.bones.get(name)
        pb = arm_obj.pose.bones.get(name)
        if not b:
            continue
        bones_report[name] = {"parent": b.parent.name if b.parent else None, "useDeform": b.use_deform,
                              "useConnect": b.use_connect, "head": list(b.head_local), "tail": list(b.tail_local),
                              "poseConstraints": [{"name": c.name, "type": c.type, "mute": c.mute} for c in pb.constraints] if pb else [],
                              "boneCollections": [c.name for c in b.collections] if hasattr(b, "collections") else [],
                              "rotationMode": pb.rotation_mode if pb else None,
                              "rotationEuler": list(pb.rotation_euler) if pb else None,
                              "rotationQuat": list(pb.rotation_quaternion) if pb else None,
                              "scale": list(pb.scale) if pb else None}
    arm_mods = [{"name": m.name, "type": m.type} for m in mesh_obj.modifiers]
    # Constraints live on the armature object or pose bones.
    arm_constraints = [{"name": c.name, "type": c.type, "mute": c.mute} for c in arm_obj.constraints]
    driven = []
    if arm_obj.animation_data:
        for fc in (arm_obj.animation_data.drivers or []):
            driven.append(fc.data_path)
    report = {"source": bpy.data.filepath, "groups": groups[:80], "keyBones": bones_report,
              "armatureConstraints": arm_constraints, "drivers": driven, "meshModifiers": arm_mods}
    (out / "rig-bind.json").write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")
    print("RIG_BIND_GROUPS", json.dumps(groups[:35], ensure_ascii=True), flush=True)
    print("RIG_BIND_KEY", json.dumps(bones_report, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
