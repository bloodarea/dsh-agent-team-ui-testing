"""Scan upper-arm local-Z angles for a natural arms-down pose (Kanade source space)."""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Matrix


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    obj = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]
    arm = bpy.data.objects["Kanade-Original-Skin-Base_arm"]
    me = obj.data
    # Rest-pose vertex coordinates; left/right hand regions in rest A-pose.
    co = np.empty(len(me.vertices) * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    p = co.reshape(-1, 3).astype(np.float64)
    handL = np.where(p[:, 0] > 0.38)[0]
    handR = np.where(p[:, 0] < -0.38)[0]
    arm.data.pose_position = "POSE"
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    reports = []
    target = np.array([0.23, -0.06, 0.82])  # desired hanging-hand centroid in source space
    for axis in (0, 1, 2):
      for d in (-90, -75, -60, -45, -30, -15, 15, 30, 45, 60, 75, 90):
        deg = d
        for pb in arm.pose.bones:
            pb.matrix_basis = Matrix.Identity(4)
        for name in ("腕.L", "腕.R"):
            pb = arm.pose.bones[name]
            pb.rotation_mode = "XYZ"
            e = pb.rotation_euler.copy(); e[axis] = math.radians(deg); pb.rotation_euler = e
        bpy.context.view_layer.update()
        ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()); em = ev.to_mesh()
        c = np.empty(len(em.vertices) * 3, dtype=np.float32); em.vertices.foreach_get("co", c)
        w = c.reshape(-1, 3).astype(np.float64)
        hl, hr = w[handL], w[handR]
        reports.append({"axis": "XYZ"[axis], "deg": deg,
                        "handLCentroid": hl.mean(0).tolist(), "handRCentroid": hr.mean(0).tolist(),
                        "handLMin": hl.min(0).tolist(), "handLMax": hl.max(0).tolist(),
                        "handRMin": hr.min(0).tolist(), "handRMax": hr.max(0).tolist(),
                        "boundsXMin": float(w[:, 0].min()), "boundsXMax": float(w[:, 0].max()),
                        "handLTargetDistance": float(np.linalg.norm(hl.mean(0) - target))})
        ev.to_mesh_clear()
        r = reports[-1]
        print("ARMSCAN", "XYZ"[axis], deg, "handL", [round(v,3) for v in r["handLCentroid"]],
              "targetDist", round(r["handLTargetDistance"],3), flush=True)
    reports.sort(key=lambda x: x["handLTargetDistance"])
    Path(args.out).write_text(json.dumps(reports, indent=2), encoding="utf-8")
    print("ARMSCAN_BEST", [(x["axis"], x["deg"], round(x["handLTargetDistance"],3),
                            [round(v,3) for v in x["handLCentroid"]]) for x in reports[:10]], flush=True)


if __name__ == "__main__":
    main()
