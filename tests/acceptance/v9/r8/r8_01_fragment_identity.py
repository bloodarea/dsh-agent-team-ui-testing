"""Identify which R7-02 real part has geometry in the floating-cuff region."""
import json
from pathlib import Path
import bpy
import numpy as np

obj_report = []
for obj in bpy.data.objects:
    if obj.type != "MESH":
        continue
    me = obj.data
    nf = len(me.polygons)
    if nf == 0:
        continue
    co = np.empty(len(me.vertices) * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    mw = np.array(obj.matrix_world, dtype=np.float64)
    p = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
    starts = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
    totals = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_total", totals)
    if not np.all(totals == 3):
        continue
    tri = loops[starts[:, None] + np.arange(3)[None, :]]
    cent = p[tri].mean(axis=1)
    side = (np.abs(cent[:, 1]) > 0.12) & (cent[:, 2] > -0.06) & (cent[:, 2] < 0.08)
    row = {"object": obj.name, "faces": nf, "facesInCuffRegion": int(side.sum())}
    if side.any():
        q = cent[side]
        row.update({"centroidMin": q.min(0).tolist(), "centroidMax": q.max(0).tolist()})
    obj_report.append(row)
out = {"source": bpy.data.filepath, "region": "abs(y)>0.12, -0.06<z<0.08", "objects": obj_report}
Path("E:/DSH-R8-20261224/fit/fragment_identity.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
print("FRAGMENT_ID", json.dumps([r for r in obj_report if r["facesInCuffRegion"]], ensure_ascii=True), flush=True)
