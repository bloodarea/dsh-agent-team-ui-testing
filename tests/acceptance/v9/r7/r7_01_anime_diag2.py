"""Detail on non-manifold edges: adjacent faces' centroid / material / size."""
import sys

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=argv[0], load_ui=False, use_scripts=False)
me = [o for o in bpy.data.objects if o.type == "MESH"][0].data
co = np.empty(len(me.vertices) * 3, np.float32)
me.vertices.foreach_get("co", co)
co = co.reshape(-1, 3)
lv = np.empty(len(me.loops), np.int32)
me.loops.foreach_get("vertex_index", lv)
tri = lv.reshape(-1, 3)
mi = np.empty(len(me.polygons), np.int32)
me.polygons.foreach_get("material_index", mi)
q = np.round(co / 1e-6).astype(np.int64)
_, inv = np.unique(q, axis=0, return_inverse=True)
inv = inv.astype(np.int64)
triw = inv[tri]
e = np.sort(np.concatenate([triw[:, [0, 1]], triw[:, [1, 2]], triw[:, [2, 0]]], 0), axis=1)
uniq, c = np.unique(e, axis=0, return_counts=True)
nm = uniq[c > 2]
print("NM edges", len(nm))
# map edge -> faces
from collections import defaultdict
ef = defaultdict(list)
for fi, t in enumerate(triw):
    for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
        k = (min(a, b), max(a, b))
        ef[k].append(fi)
for k in [tuple(x) for x in nm[:12]]:
    fs = ef[k]
    info = []
    for fi in fs:
        cen = co[tri[fi]].mean(0)
        a = co[tri[fi, 1]] - co[tri[fi, 0]]
        b = co[tri[fi, 2]] - co[tri[fi, 0]]
        area = 0.5 * float(np.linalg.norm(np.cross(a, b)))
        info.append(f"f{fi} mat{int(mi[fi])} c=({cen[0]:+.4f},{cen[1]:+.4f},{cen[2]:+.4f}) area={area:.2e}")
    print("EDGE", [round(float(v), 4) for v in co[list(k)[0]]], "|", " ;; ".join(info))
sys.stdout.flush()
