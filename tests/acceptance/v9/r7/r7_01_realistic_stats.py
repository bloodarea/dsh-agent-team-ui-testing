"""R7-01 realistic: fine geometry statistics for input meshes (read-only).

Usage:
  blender -b --factory-startup --python-exit-code 1 --python \
      tests/acceptance/v9/r7/r7_01_realistic_stats.py -- <blend> <out.json> <kind:head|body>

Emits: vertex/poly counts, connected components (union-find over mesh edges),
mesh-wide edge-incidence (open edges / non-manifold edges), fine z-slice radial
profiles, and radial histograms for chosen z bands.  No data is modified.
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np

ENTRY = None


def uf_components(n, e0, e1):
    """Union-find over n vertices given edge arrays (int32)."""
    parent = np.arange(n, dtype=np.int64)
    # iterative pointer jumping + union
    e0 = e0.astype(np.int64)
    e1 = e1.astype(np.int64)
    for _ in range(60):
        p0 = parent[e0]
        p1 = parent[e1]
        # union: attach larger root to smaller root
        hi = np.maximum(p0, p1)
        lo = np.minimum(p0, p1)
        np.minimum.at(parent, hi, lo)
        # pointer jumping (path halving)
        parent = parent[parent]
        parent = parent[parent]
        if np.array_equal(parent[e0], parent[e1]):
            break
    # final compress
    for _ in range(20):
        p = parent[parent]
        if np.array_equal(p, parent):
            break
        parent = p
    roots, counts = np.unique(parent, return_counts=True)
    return parent, roots, counts


def edge_incidence(tris):
    """Return (unique edge keys, counts) for triangle vertex index array (F,3)."""
    n = int(tris.max()) + 1
    a = np.concatenate([tris[:, 0], tris[:, 1], tris[:, 2]]).astype(np.int64)
    b = np.concatenate([tris[:, 1], tris[:, 2], tris[:, 0]]).astype(np.int64)
    lo = np.minimum(a, b)
    hi = np.maximum(a, b)
    key = lo * n + hi
    uk, cnt = np.unique(key, return_counts=True)
    return uk, cnt, n


def tri_arrays(me):
    lv = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    tris = lv.reshape(-1, 3)
    return tris


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    blend, out, kind = argv[0], Path(argv[1]), argv[2]
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    ob = [o for o in bpy.data.objects if o.type == "MESH"][0]
    me = ob.data
    co = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    tris = tri_arrays(me)
    rep = {"file": blend, "kind": kind, "verts": len(co), "tris": len(tris)}

    # --- edge incidence (watertightness) ---
    uk, cnt, nvert = edge_incidence(tris)
    rep["edges"] = int(len(uk))
    rep["edge_count_hist"] = {int(k): int(v) for k, v in zip(*np.unique(cnt, return_counts=True))}
    rep["open_edges"] = int((cnt == 1).sum())
    rep["nonmanifold_edges"] = int((cnt > 2).sum())

    # --- connected components ---
    pid, roots, counts = uf_components(nvert, uk // nvert, uk % nvert)
    order = np.argsort(-counts)
    comps = []
    for oi in order[:30]:
        root = roots[oi]
        m = pid == root
        c = co[m]
        comps.append({
            "root": int(root), "verts": int(counts[oi]),
            "bbox_min": [round(float(x), 4) for x in c.min(axis=0)],
            "bbox_max": [round(float(x), 4) for x in c.max(axis=0)],
        })
    rep["components"] = comps
    rep["component_count"] = int(len(roots))
    rep["largest_component_fraction"] = round(float(counts.max()) / float(nvert), 5)

    # --- fine z-slice profile ---
    def zprof(zlo, zhi, step, with_rhist=False):
        rows = []
        zs = np.arange(zlo, zhi, step)
        for z0 in zs:
            m = (co[:, 2] >= z0) & (co[:, 2] < z0 + step)
            c = int(m.sum())
            if c == 0:
                rows.append({"z0": round(float(z0), 4), "n": 0})
                continue
            p = co[m]
            r = np.sqrt(p[:, 0] ** 2 + p[:, 1] ** 2)
            row = {
                "z0": round(float(z0), 4), "n": c,
                "x": [round(float(p[:, 0].min()), 4), round(float(p[:, 0].max()), 4)],
                "y": [round(float(p[:, 1].min()), 4), round(float(p[:, 1].max()), 4)],
                "r": [round(float(r.min()), 4), round(float(np.percentile(r, 25)), 4),
                      round(float(np.median(r)), 4), round(float(np.percentile(r, 75)), 4),
                      round(float(r.max()), 4)],
            }
            if with_rhist:
                h, _ = np.histogram(r, bins=np.arange(0.0, 0.48, 0.02))
                row["rhist"] = [int(x) for x in h]
            rows.append(row)
        return rows

    if kind == "body":
        rep["z_fine"] = zprof(0.18, 0.50, 0.01, with_rhist=True)
        rep["z_full"] = zprof(-0.50, 0.50, 0.05)
    else:
        rep["z_fine"] = zprof(-0.50, -0.20, 0.01, with_rhist=True)
        rep["z_full"] = zprof(-0.50, 0.50, 0.05)

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print("STATS_OK", kind, "verts", len(co), "components", len(roots), "open", rep["open_edges"])


main()
