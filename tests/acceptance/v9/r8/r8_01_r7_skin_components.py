"""Find connected components among R7 final-merged label0 (SKIN) faces.
Used to separate the true contiguous body skin shell from label0 garment/ruffle
pieces mislabelled as skin by the automatic partition."""
import argparse
import json
from pathlib import Path
import sys
import time

import bpy
import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    obj = next(o for o in bpy.data.objects if o.type == "MESH"); me = obj.data
    nv = len(me.vertices); nf = len(me.polygons)
    labels = np.load(args.labels)["labels"]
    co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    mw = np.array(obj.matrix_world, dtype=np.float64)
    p = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
    starts = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
    tris = loops[starts[:, None] + np.arange(3)[None, :]]
    sel = np.where(labels == 0)[0]
    t = tris[sel]
    t0 = time.monotonic()
    parent = np.arange(nv, dtype=np.int32); size = np.ones(nv, dtype=np.int32)
    # Iterative path-halving find over flat arrays.
    for a, b in np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]], axis=0).tolist():
        # find a
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        while parent[b] != b:
            parent[b] = parent[parent[b]]; b = parent[b]
        if a != b:
            if size[a] < size[b]:
                a, b = b, a
            parent[b] = a; size[a] += size[b]
    # Compress roots for selected vertices/faces.
    roots = {}
    for v in np.unique(t).tolist():
        a = v
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        roots[v] = int(a)
    face_root = np.array([roots[int(v)] for v in t[:, 0].tolist()], dtype=np.int32)
    vals, cnts = np.unique(face_root, return_counts=True)
    order = np.argsort(-cnts)
    comp_report = []
    for k in order[:30]:
        r = int(vals[k]); mask = face_root == r
        vv = np.unique(t[mask]); q = p[vv]
        comp_report.append({"root": r, "faces": int(cnts[k]), "vertices": int(len(vv)),
                            "boundsMin": q.min(0).tolist(), "boundsMax": q.max(0).tolist()})
    out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out.with_suffix(".npz"), skinRoots=np.array(sorted(roots.items()), dtype=np.int32),
                        faceRoots=face_root, selectedFaces=sel.astype(np.int32))
    rep = {"source": bpy.data.filepath, "label0Faces": int(len(sel)), "label0Vertices": len(roots),
           "componentCount": int(len(vals)), "components": comp_report, "seconds": time.monotonic() - t0}
    out.with_suffix(".json").write_text(json.dumps(rep, indent=2, ensure_ascii=True), encoding="utf-8")
    print("SKIN_COMPONENTS", json.dumps({"count": len(vals), "top": comp_report[:12]}, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
