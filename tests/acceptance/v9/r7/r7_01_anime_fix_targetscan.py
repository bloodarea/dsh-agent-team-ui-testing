"""R7-01-ANIME-FIX round 2: identify the faces behind the two regressions.

(A) weld-space (1e-6) non-manifold edges: which index edges collapse together, and what are
    the 4 faces on the merged edge (material, area, aspect, UV colour, whether the vertices
    are cleanup vertex-split copies that are still within 1e-6).
(B) pose-flipped faces: area, aspect ratio, edge lengths, rest/posed normal dot, material and
    UV colour -- to decide between "eliminate the needle cap triangle" and "prove invisible".

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_fix_targetscan.py -- \
      <merged.blend> <verify-report.json> <out.json>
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
nf = len(tri)
area = np.empty(nf, dtype=np.float32)
me.polygons.foreach_get("area", area)
mat = np.empty(nf, dtype=np.int32)
me.polygons.foreach_get("material_index", mat)
uv = np.empty(len(me.loops) * 2, dtype=np.float32)
me.uv_layers.active.data.foreach_get("uv", uv)
uv = uv.reshape(-1, 2)


def tex_for(slot):
    m = obj.material_slots[slot].material if slot < len(obj.material_slots) else None
    if not m or not m.node_tree:
        return None
    for n in m.node_tree.nodes:
        if n.type == "TEX_IMAGE" and n.image:
            w, h = int(n.image.size[0]), int(n.image.size[1])
            px = np.empty(w * h * 4, dtype=np.float32)
            n.image.pixels.foreach_get(px)
            return (px.reshape(-1, 4), w, h)
    return None


TEX = {0: tex_for(0), 1: tex_for(1)}


def srgb255(a):
    s = np.where(a <= 0.0031308, a * 12.92, 1.055 * np.power(np.maximum(a, 1e-8), 1 / 2.4) - 0.055)
    return s * 255.0


def face_info(fi):
    t = tri[fi]
    p = co[t].astype(np.float64)
    el = [np.linalg.norm(p[1] - p[2]), np.linalg.norm(p[2] - p[0]), np.linalg.norm(p[0] - p[1])]
    hi = max(el)
    ar = hi / max(2.0 * float(area[fi]) / max(hi, 1e-12), 1e-12)
    tx = TEX.get(int(mat[fi]))
    cols = []
    if tx is not None:
        px, w, h = tx
        for k in range(3):
            u = uv[fi * 3 + k]
            ix = int(np.clip(u[0] * w, 0, w - 1)) % w
            iy = int(np.clip(u[1] * h, 0, h - 1)) % h
            cols.append([round(float(v), 1) for v in srgb255(px[iy * w + ix, :3])])
    return {
        "face": int(fi), "materialIndex": int(mat[fi]), "areaM2": float(area[fi]),
        "edgesM": [round(float(v), 6) for v in el],
        "aspectLongOverHeight": round(float(ar), 2),
        "centroid": [round(float(v), 6) for v in p.mean(axis=0)],
        "cornerSrgb255": cols,
        "verts": [int(v) for v in t],
        "positions": [[round(float(x), 6) for x in p[k]] for k in range(3)],
    }


# ---------------- (A) weld-space non-manifold edges ----------------------------
q = np.round(co.astype(np.float64) / 1e-6).astype(np.int64)
uw, inv, cnt = np.unique(q, axis=0, return_inverse=True, return_counts=True)
inv = inv.astype(np.int64)
triw = inv[tri]
ew = np.sort(np.concatenate([triw[:, [0, 1]], triw[:, [1, 2]], triw[:, [2, 0]]], 0), axis=1)
uw2, cw = np.unique(ew, axis=0, return_counts=True)
nmw = np.nonzero(cw > 2)[0]
res = {"blend": blend, "verts": int(nv), "faces": int(nf),
       "weldedVerts": int(len(uw)), "coincidentVertexGroups": int((cnt > 1).sum()),
       "weldNonManifoldEdges": int(len(nmw)), "weldItems": []}
for k in nmw:
    a, b = int(uw2[k][0]), int(uw2[k][1])
    pa = co[inv == a].astype(np.float64).mean(axis=0)
    pb = co[inv == b].astype(np.float64).mean(axis=0)
    # every index edge whose welded endpoints are (a,b)
    m = ((np.sort(inv[tri[:, [0, 1]]], axis=1) == [a, b]).all(axis=1)
         | (np.sort(inv[tri[:, [1, 2]]], axis=1) == [a, b]).all(axis=1)
         | (np.sort(inv[tri[:, [2, 0]]], axis=1) == [a, b]).all(axis=1))
    fi = np.nonzero(m)[0]
    res["weldItems"].append({
        "weldedEdge": [a, b], "incidence": int(cw[k]),
        "endA": [int(inv.tolist().count(a)) if False else int((inv == a).sum())],
        "endB": int((inv == b).sum()),
        "midpoint": [round(float(v), 6) for v in 0.5 * (pa + pb)],
        "lengthM": round(float(np.linalg.norm(pb - pa)), 6),
        "faces": [face_info(int(f)) for f in fi],
    })
    print("[targetscan] weld nm edge", k, "incidence", int(cw[k]),
          "faces", len(fi), "len", round(float(np.linalg.norm(pb - pa)), 6))
    sys.stdout.flush()

# ---------------- (B) pose flipped faces --------------------------------------
def smoothstep(w):
    return w * w * (3 - 2 * w)


def pose(c, p):
    z = c[:, 2]
    z_lo, z_hi = p["z_lo"], p["z_hi"]
    if p["kind"] == "shrug":
        w = smoothstep(np.clip((z_hi - z) / max(1e-6, (z_hi - z_lo)), 0.0, 1.0))
        out = c.copy()
        out[:, 2] += p["dz"] * w
    else:
        w = smoothstep(np.clip((z - z_lo) / max(1e-6, (z_hi - z_lo)), 0.0, 1.0))
        pivot = np.array(p["pivot"], dtype=np.float64)
        rel = c.astype(np.float64) - pivot
        ang = np.radians(p["angle"] if p["kind"] != "turn_neg" else -p["angle"])
        cs, sn = np.cos(ang), np.sin(ang)
        if p["kind"] == "nod":
            newrel = np.stack([rel[:, 0] * cs - rel[:, 2] * sn, rel[:, 1],
                               rel[:, 0] * sn + rel[:, 2] * cs], 1)
        else:
            newrel = np.stack([rel[:, 0] * cs - rel[:, 1] * sn,
                               rel[:, 0] * sn + rel[:, 1] * cs, rel[:, 2]], 1)
        out = pivot + rel + (newrel - rel) * w[:, None]
    return out.astype(np.float32), np.linalg.norm(out - c, axis=1) > 1e-9


def normals(c, t):
    n = np.cross(c[t[:, 1]] - c[t[:, 0]], c[t[:, 2]] - c[t[:, 0]])
    ln = np.linalg.norm(n, axis=1)
    return n / np.maximum(ln, 1e-12)[:, None]


n1 = normals(co, tri)
res["poseFlips"] = {}
for name, p in ver["poses"]["parameters"].items():
    newco, moved = pose(co, p)
    n2 = normals(newco, tri)
    dot = np.einsum("ij,ij->i", n2, n1)
    m = moved[tri].all(axis=1) & (dot < 0)
    idx = np.nonzero(m)[0]
    rows = []
    for f in idx:
        d = face_info(int(f))
        d["restNormalDot"] = round(float(dot[f]), 6)
        d["restNormal"] = [round(float(v), 4) for v in n1[f]]
        rows.append(d)
    res["poseFlips"][name] = {"flippedFaces": int(len(idx)), "faces": rows}
    print("[targetscan] pose", name, "flipped", len(idx))
    sys.stdout.flush()

open(out_json, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=1))
print("TARGETSCAN_OK", out_json)
sys.stdout.flush()
os._exit(0)
