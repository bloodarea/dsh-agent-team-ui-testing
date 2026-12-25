"""Numeric flexion-axis checks for lower limb bones on final rigged body tests."""
import json
import math
import bpy
import numpy as np

body = bpy.data.objects["FittedRiggedBody"]; arm = bpy.data.objects["Kanade-Original-Skin-Base_arm"]
def coords():
    bpy.context.view_layer.update()
    ev = body.evaluated_get(bpy.context.evaluated_depsgraph_get()); em = ev.to_mesh()
    co = np.empty(len(em.vertices) * 3, dtype=np.float32); em.vertices.foreach_get("co", co); ev.to_mesh_clear()
    return co.reshape(-1, 3).astype(np.float64)
rest = coords(); tests = []
for name in ("足.L", "足.R", "ひざ.L", "ひざ.R", "足D.L", "足D.R", "ひざD.L", "ひざD.R"):
    if name not in arm.pose.bones:
        tests.append({"bone": name, "present": False}); continue
    pb = arm.pose.bones[name]; pb.rotation_mode = "XYZ"; old = pb.rotation_euler.copy()
    best = None
    for ax in range(3):
        pb.rotation_euler = old; e = pb.rotation_euler.copy(); e[ax] = math.radians(20.0); pb.rotation_euler = e
        c = coords(); d = np.linalg.norm(c - rest, axis=1)
        row = {"axis": "XYZ"[ax], "deg": 20, "movedVertices": int((d > 1e-5).sum()), "maxDisplacementM": float(d.max())}
        tests.append({"bone": name, **row})
    pb.rotation_euler = old; coords()
rep = {"file": bpy.data.filepath, "tests": tests, "finalRestoreMaxErrorM": float(np.linalg.norm(coords() - rest, axis=1).max())}
print("LEG_POSE_CHECK", json.dumps(rep, ensure_ascii=True), flush=True)
