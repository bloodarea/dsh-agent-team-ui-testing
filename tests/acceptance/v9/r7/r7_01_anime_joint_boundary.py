"""Count welded boundary edges inside the pre-registered joint region of the merged mesh."""
import json
import sys

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
blend, out_json = argv[0], argv[1]
bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
me = [o for o in bpy.data.objects if o.type == "MESH"][0].data
co = np.empty(len(me.vertices) * 3, np.float32)
me.vertices.foreach_get("co", co)
co = co.reshape(-1, 3)
lv = np.empty(len(me.loops), np.int32)
me.loops.foreach_get("vertex_index", lv)
tri = lv.reshape(-1, 3)
q = np.round(co / 1e-6).astype(np.int64)
_, inv = np.unique(q, axis=0, return_inverse=True)
inv = inv.astype(np.int64)
nw = int(inv.max() + 1)
wco = np.zeros((nw, 3))
cntv = np.bincount(inv, minlength=nw).astype(float)
for k in range(3):
    wco[:, k] = np.bincount(inv, weights=co[:, k], minlength=nw) / cntv
triw = inv[tri]
e = np.sort(np.concatenate([triw[:, [0, 1]], triw[:, [1, 2]], triw[:, [2, 0]]], 0), axis=1)
uniq, c = np.unique(e, axis=0, return_counts=True)
b = uniq[c == 1]
cc = 0.5 * (wco[b[:, 0]] + wco[b[:, 1]])
SEAM_Z = 0.336
inband = (np.abs(cc[:, 2] - SEAM_Z) <= 0.06) & (np.hypot(cc[:, 0] - 0.049, cc[:, 1] + 0.001) <= 0.13)
res = {"boundaryEdges": int(len(b)), "inJointRegion": int(inband.sum()),
       "zRange": [round(float(cc[:, 2].min()), 4), round(float(cc[:, 2].max()), 4)] if len(b) else None,
       "jointCentroids": [round(float(v), 4) for v in cc[inband][:, 2]] if inband.any() else [],
       "nonManifoldEdges": int((c > 2).sum())}
print("JOINTBOUNDARY", json.dumps(res))
open(out_json, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=1))
sys.stdout.flush()
