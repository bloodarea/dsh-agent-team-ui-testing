"""Additional numeric pose checks on the final repaired rigged body test files."""
import json
from pathlib import Path
import bpy
import numpy as np
import math

body = bpy.data.objects["FittedRiggedBody"]
arm = bpy.data.objects["Kanade-Original-Skin-Base_arm"]
def coords():
    bpy.context.view_layer.update()
    ev = body.evaluated_get(bpy.context.evaluated_depsgraph_get()); em = ev.to_mesh()
    co = np.empty(len(em.vertices) * 3, dtype=np.float32); em.vertices.foreach_get("co", co); ev.to_mesh_clear()
    return co.reshape(-1, 3).astype(np.float64)
rest = coords()
all_bones = {b.name for b in arm.pose.bones}
tests = []
for name in ("ひじ.L", "ひじ.R", "足.L", "ひざ.L", "手首.L", "頭"):
    if name not in all_bones:
        tests.append({"bone": name, "present": False}); continue
    pb = arm.pose.bones[name]; pb.rotation_mode = "XYZ"; old = pb.rotation_euler.copy()
    pb.rotation_euler = (0.0, 0.0, math.radians(20.0))
    moved_co = coords(); d = np.linalg.norm(moved_co - rest, axis=1)
    tests.append({"bone": name, "present": True, "axis": "localZ", "deg": 20,
                  "movedVertices": int((d > 1e-5).sum()), "maxDisplacementM": float(d.max())})
    pb.rotation_euler = old; coords()
end_err = float(np.linalg.norm(coords() - rest, axis=1).max())
rep = {"file": bpy.data.filepath, "tests": tests, "finalRestoreMaxErrorM": end_err}
print("POSE_CHECK", json.dumps(rep, ensure_ascii=True), flush=True)
