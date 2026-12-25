"""Structure preflight for one or more R7-02 split objects (read-only).

Answers whether an extracted R7 part is a suitable animatable/transferable mesh.
It does not modify or save the input, and does not claim visual or fitting pass.
"""
import argparse
import json
from pathlib import Path
import sys
import time

import bpy
import numpy as np


def union_stats(n, edges):
    parent = list(range(n))
    size = [1] * n

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for a, b in edges.tolist():
        ra, rb = find(a), find(b)
        if ra != rb:
            if size[ra] < size[rb]:
                ra, rb = rb, ra
            parent[rb] = ra
            size[ra] += size[rb]
    roots = [size[i] for i in range(n) if parent[i] == i]
    roots.sort(reverse=True)
    labels = np.array([find(i) for i in range(n)], dtype=np.int64)
    return roots, labels


def audit_object(obj, decimals=6):
    t0 = time.monotonic()
    me = obj.data
    nv, nf = len(me.vertices), len(me.polygons)
    co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    mw = np.array(obj.matrix_world, dtype=np.float64)
    p = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    totals = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_total", totals)
    starts = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
    loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
    sizes = np.unique(totals, return_counts=True)
    row = {"object": obj.name, "vertices": nv, "faces": nf, "faceSizes": {str(k): int(v) for k, v in zip(*sizes)},
           "boundsMin": p.min(0).tolist(), "boundsMax": p.max(0).tolist(),
           "matrixWorldIsIdentity": bool(np.allclose(mw, np.eye(4), atol=1e-9)),
           "materials": [s.material.name if s.material else None for s in obj.material_slots],
           "uvLayers": [x.name for x in me.uv_layers],
           "shapeKeys": len(me.shape_keys.key_blocks) if me.shape_keys else 0,
           "modifiers": [{"name": m.name, "type": m.type} for m in obj.modifiers],
           "vertexGroups": len(obj.vertex_groups)}
    all_tri = bool(np.all(totals == 3))
    if not all_tri:
        row["topology"] = "needs polygon triangulation; raw-only preflight not implemented for nontri"
        row["seconds"] = time.monotonic() - t0
        return row
    tri = loops[starts[:, None] + np.arange(3)[None, :]]
    # Weld vertices that differ only by row duplication (UV/normal/material seams).
    q = np.round(p, decimals)
    _, weld = np.unique(q, axis=0, return_inverse=True)
    wt = weld[tri]
    keep = (wt[:, 0] != wt[:, 1]) & (wt[:, 1] != wt[:, 2]) & (wt[:, 0] != wt[:, 2])
    wt = wt[keep]
    e = np.concatenate([wt[:, [0, 1]], wt[:, [1, 2]], wt[:, [2, 0]]], axis=0)
    e = np.sort(e, axis=1)
    we, wc = np.unique(e, axis=0, return_counts=True)
    wv = int(weld.max()) + 1
    val = np.bincount(np.concatenate([we[:, 0], we[:, 1]]), minlength=wv)
    comps, labels = union_stats(wv, we)
    area = None
    try:
        a, b, c = p[tri[:, 0]], p[tri[:, 1]], p[tri[:, 2]]
        ar = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
        area = {"sum": float(ar.sum()), "zeroOrLt1e-12": int((ar < 1e-12).sum()),
                "minPositive": float(ar[ar > 0].min()) if (ar > 0).any() else None}
    except Exception as ex:
        area = {"error": repr(ex)}
    row.update({"rawVertices": nv, "weldedVertices": int(wv), "duplicateRowVertices": int(nv - wv),
                "degenerateTrianglesAfterWeld": int((~keep).sum()), "weldedTriangles": int(len(wt)),
                "weldedEdges": int(len(we)),
                "edgeFaceCounts": {"one": int((wc == 1).sum()), "two": int((wc == 2).sum()),
                                   "overTwo": int((wc > 2).sum()), "max": int(wc.max()) if len(wc) else 0},
                "valence": {"le2": int((val <= 2).sum()), "eq3": int((val == 3).sum()), "eq4": int((val == 4).sum()),
                            "eq5": int((val == 5).sum()), "gt5": int((val > 5).sum())},
                "connectedComponentsAfterWeld": len(comps), "largestComponents": comps[:10],
                "componentSizeCounts": {"eq1": comps.count(1), "le4": sum(x <= 4 for x in comps),
                                         "le16": sum(x <= 16 for x in comps), "ge1000": sum(x >= 1000 for x in comps)},
                "area": area, "seconds": time.monotonic() - t0})
    # Bounds of the largest shells help identify which garment panels they are.
    wcoords = np.zeros((wv, 3), dtype=np.float64)
    wcoords[weld] = p
    face_root = labels[wt[:, 0]]
    root_tris = np.bincount(face_root, minlength=wv)
    root_order = sorted((int(r) for r in np.unique(face_root)), key=lambda r: -int(root_tris[r]))
    detail = []
    for r in root_order[:12]:
        ids = np.where(labels == r)[0]
        q = wcoords[ids]
        detail.append({"root": r, "triangles": int(root_tris[r]), "vertices": int(len(ids)),
                       "boundsMin": q.min(0).tolist(), "boundsMax": q.max(0).tolist(),
                       "center": q.mean(0).tolist()})
    row["largestComponentDetails"] = detail
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--parts", required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report = {"source": bpy.data.filepath, "parts": []}
    for part in args.parts.split(","):
        obj = bpy.data.objects.get(part)
        if not obj or obj.type != "MESH":
            report["parts"].append({"object": part, "error": "mesh object missing"})
            print("CLOTHING_PREFLIGHT", part, "MISSING", flush=True)
            continue
        r = audit_object(obj)
        report["parts"].append(r)
        print("CLOTHING_PREFLIGHT", json.dumps(r, ensure_ascii=True), flush=True)
    (out / "clothing-preflight.json").write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")


if __name__ == "__main__":
    main()
