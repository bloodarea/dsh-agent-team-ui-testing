"""Diagnose remaining welded boundary / non-manifold edges of the merged copy."""
import sys

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
blend = argv[0]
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
cnt = np.bincount(inv, minlength=nw).astype(float)
for k in range(3):
    wco[:, k] = np.bincount(inv, weights=co[:, k], minlength=nw) / cnt
triw = inv[tri]
deg = (triw[:, 0] == triw[:, 1]) | (triw[:, 1] == triw[:, 2]) | (triw[:, 0] == triw[:, 2])
triw = triw[~deg]
e = np.sort(np.concatenate([triw[:, [0, 1]], triw[:, [1, 2]], triw[:, [2, 0]]], 0), axis=1)
uniq, c = np.unique(e, axis=0, return_counts=True)
b = uniq[c == 1]
nm = uniq[c > 2]
print("boundary", len(b), "nonmanifold", len(nm))
for label, arr in (("B", b), ("NM", nm)):
    if len(arr) == 0:
        continue
    cc = 0.5 * (wco[arr[:, 0]] + wco[arr[:, 1]])
    print(label, "z-range", round(float(cc[:, 2].min()), 4), round(float(cc[:, 2].max()), 4))
    for i in range(min(len(arr), 60)):
        p = cc[i]
        print(f"  {label} z={p[2]:+.4f} x={p[0]:+.4f} y={p[1]:+.4f} "
              f"r={np.hypot(p[0], p[1]):.4f} count={int(c[c>1][0]) if label=='NM' else 1}")
    # how many faces use the non-manifold edge
    if label == "NM":
        rows = []
        for u, v in nm[:60]:
            rows.append(int(c[np.where((uniq[:,0]==u)&(uniq[:,1]==v))[0][0]]))
        print("  NM face counts", rows[:60])
# material index histogram for faces adjacent to boundary edges
mi = np.empty(len(me.polygons), np.int32)
me.polygons.foreach_get("material_index", mi)
print("material counts", {int(k): int(v) for k, v in zip(*np.unique(mi, return_counts=True))})
# which material does the geometry near the seam belong to
for z0 in (0.33, 0.335, 0.34, 0.345, 0.35):
    m = np.abs(wco[:, 2] - z0) < 0.002
    print("z", z0, "n", int(m.sum()))
sys.stdout.flush()
