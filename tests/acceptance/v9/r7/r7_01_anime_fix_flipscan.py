"""R7-01-ANIME-FIX: locate the faces that flip under the four regression poses.

Replicates r7_01_anime_verify.py's pose_transform / flip test exactly (parameters are read
back from verify-report.json so nothing is guessed) and reports where the flipped faces are,
their area, and how close they are to the sub-millimetre cluster the cleanup micro-weld
touched.
"""
import json
import os
import sys

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
blend, ver_json, out_json = argv[0], argv[1], argv[2]
ver = json.loads(open(ver_json, encoding="utf-8").read())

bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
obj = [o for o in bpy.data.objects if o.type == "MESH"][0]
me = obj.data
nv = len(me.vertices)
co = np.empty(nv * 3, dtype=np.float32)
me.vertices.foreach_get("co", co)
co = co.reshape(-1, 3)
lv = np.empty(len(me.loops), dtype=np.int32)
me.loops.foreach_get("vertex_index", lv)
tri = lv.reshape(-1, 3)
area = np.empty(len(me.polygons), dtype=np.float32)
me.polygons.foreach_get("area", area)


def smoothstep(w):
    return w * w * (3 - 2 * w)


def pose(co, p):
    z = co[:, 2]
    z_lo, z_hi = p["z_lo"], p["z_hi"]
    if p["kind"] == "shrug":
        w = np.clip((z_hi - z) / max(1e-6, (z_hi - z_lo)), 0.0, 1.0)
        w = smoothstep(w)
        out = co.copy()
        out[:, 2] += p["dz"] * w
        newrel = None
    else:
        w = np.clip((z - z_lo) / max(1e-6, (z_hi - z_lo)), 0.0, 1.0)
        w = smoothstep(w)
        pivot = np.array(p["pivot"], dtype=np.float64)
        rel = co.astype(np.float64) - pivot
        ang = np.radians(p["angle"] if p["kind"] != "turn_neg" else -p["angle"])
        c, s = np.cos(ang), np.sin(ang)
        if p["kind"] == "nod":
            xr = rel[:, 0] * c - rel[:, 2] * s
            zr = rel[:, 0] * s + rel[:, 2] * c
            newrel = np.stack([xr, rel[:, 1], zr], 1)
        else:
            xr = rel[:, 0] * c - rel[:, 1] * s
            yr = rel[:, 0] * s + rel[:, 1] * c
            newrel = np.stack([xr, yr, rel[:, 2]], 1)
        out = pivot + rel + (newrel - rel) * w[:, None]
    moved = np.linalg.norm(out - co, axis=1) > 1e-9
    return out.astype(np.float32), moved


def normals(c, t):
    v0 = c[t[:, 0]]
    v1 = c[t[:, 1]]
    v2 = c[t[:, 2]]
    n = np.cross(v1 - v0, v2 - v0)
    ln = np.linalg.norm(n, axis=1)
    return n / np.maximum(ln, 1e-12)[:, None], ln * 0.5


CLUSTER = np.array([0.064104, 0.068188, 0.340066])
res = {"blend": blend, "faces": int(len(tri)), "poses": {}}
for name, p in ver["poses"]["parameters"].items():
    newco, moved = pose(co, p)
    n1, _ = normals(co, tri)
    n2, _ = normals(newco, tri)
    dot = np.einsum("ij,ij->i", n2, n1)
    m = moved[tri].all(axis=1) & (dot < 0)
    idx = np.nonzero(m)[0]
    rows = []
    for i in idx[:40]:
        c = co[tri[i]].mean(axis=0)
        rows.append({"face": int(i), "areaM2": float(area[i]),
                     "centroid": [round(float(v), 6) for v in c],
                     "distToMicroClusterM": round(float(np.linalg.norm(c - CLUSTER)), 6),
                     "restNormalDot": round(float(np.einsum("i,i", n1[i], n2[i])), 6)})
    res["poses"][name] = {"flippedFaces": int(len(idx)), "detail": rows}
    print("[flipscan]", name, "flipped", len(idx))
    sys.stdout.flush()
open(out_json, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=1))
print("FLIPSCAN_OK", out_json)
sys.stdout.flush()
os._exit(0)
