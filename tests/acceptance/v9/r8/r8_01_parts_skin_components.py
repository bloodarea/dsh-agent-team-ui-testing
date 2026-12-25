"""Connected-component bounds of an R7-02 split SKIN object (read-only).
Checks whether automatic labels mixed garment sleeves/tights into SKIN."""
import argparse
import json
import sys
import time

import bpy
import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--object", default="SKIN")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    obj = bpy.data.objects[args.object]; me = obj.data
    nv = len(me.vertices); nf = len(me.polygons)
    co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    mw = np.array(obj.matrix_world, dtype=np.float64)
    p = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
    starts = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
    totals = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_total", totals)
    if not np.all(totals == 3):
        raise RuntimeError("expected triangles")
    tri = loops[starts[:, None] + np.arange(3)[None, :]]
    t0 = time.monotonic()
    parent = np.arange(nv, dtype=np.int32)
    # Simple union without size ranking but path compression.
    edges = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]], axis=0)
    for a, b in edges.tolist():
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        while parent[b] != b:
            parent[b] = parent[parent[b]]; b = parent[b]
        if a != b:
            parent[b] = a
    # Compress used vertices.
    used = np.unique(tri)
    roots = {}
    for v in used.tolist():
        a = v
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        roots[v] = int(a)
    face_root = np.array([roots[int(v)] for v in tri[:, 0].tolist()], dtype=np.int32)
    vals, cnts = np.unique(face_root, return_counts=True)
    order = np.argsort(-cnts)
    comps = []
    for k in order[:20]:
        r = int(vals[k]); fm = face_root == r
        vv = np.unique(tri[fm]); q = p[vv]
        comps.append({"root": r, "faces": int(cnts[k]), "vertices": int(len(vv)),
                      "boundsMin": q.min(0).tolist(), "boundsMax": q.max(0).tolist()})
    rep = {"source": bpy.data.filepath, "object": args.object, "faces": nf, "vertices": nv,
           "componentCount": int(len(vals)), "components": comps, "seconds": time.monotonic() - t0}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2, ensure_ascii=True)
    print("PARTS_SKIN_COMPONENTS", json.dumps({"count": len(vals), "top": comps[:10]}, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
