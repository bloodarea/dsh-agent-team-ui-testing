"""Check whether Body and Body2 are duplicate visible shells on the Kanade base."""
import argparse
import json
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    obj = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]; me = obj.data
    mats = [s.material.name if s.material else "" for s in obj.material_slots]
    co = np.empty(len(me.vertices) * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    mw = np.array(obj.matrix_world, dtype=np.float64)
    p = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
    starts = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
    mi = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("material_index", mi)
    totals = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("loop_total", totals)
    assert np.all(totals == 3)
    tri = loops[starts[:, None] + np.arange(3)[None, :]]
    _, weld = np.unique(np.round(p, 6), axis=0, return_inverse=True)
    def wids(name):
        return np.unique(weld[tri[mi == mats.index(name)]])
    b = wids("Body"); b2 = wids("Body2"); h = wids("Head")
    shared = {"Body_Body2": int(np.intersect1d(b, b2).size), "Body_Head": int(np.intersect1d(b, h).size),
              "Body2_Head": int(np.intersect1d(b2, h).size)}
    def key(t):
        return np.sort(weld[t], axis=1)
    k1 = key(tri[mi == mats.index("Body")])
    k2 = key(tri[mi == mats.index("Body2")])
    # Row key as contiguous structured view.
    def rows(k):
        return np.ascontiguousarray(k).view([("a", np.int32), ("b", np.int32), ("c", np.int32)]).ravel()
    r1, r2 = rows(k1), rows(k2)
    common = np.intersect1d(r1, r2)
    # Centroid nearest-surface distance: Body triangles against Body2 surface (actual raw rows).
    t2 = tri[mi == mats.index("Body2")]
    tree2 = BVHTree.FromPolygons([tuple(v) for v in p], [tuple(int(i) for i in t) for t in t2], all_triangles=True)
    c1 = p[tri[mi == mats.index("Body")]].mean(axis=1)
    d1 = np.array([tree2.find_nearest(Vector(c))[3] for c in c1.tolist()])
    tree1 = BVHTree.FromPolygons([tuple(v) for v in p], [tuple(int(i) for i in t) for t in tri[mi == mats.index("Body")]], all_triangles=True)
    c2 = p[t2].mean(axis=1)
    seq = np.linspace(0, len(c2) - 1, min(20000, len(c2)), dtype=int)
    d2 = np.array([tree1.find_nearest(Vector(c2[i]))[3] for i in seq.tolist()])
    qs = (0, 5, 25, 50, 75, 95, 100)
    def pct(d): return {str(q): float(np.percentile(d, q)) for q in qs}
    report = {"sharedWeldedVertexIds": shared,
              "weldedVertices": {"Body": int(len(b)), "Body2": int(len(b2)), "Head": int(len(h))},
              "bodyTriangles": int(len(k1)), "body2Triangles": int(len(k2)),
              "exactDuplicateTriangleKeyCount": int(len(common)),
              "bodyTrianglesWithExactBody2DuplicatePct": float(len(common) / len(k1) * 100),
              "bodyCentroidToBody2SurfaceDistM": {"percentiles": pct(d1), "lt1e-6": int((d1 < 1e-6).sum()),
                                                  "lt1e-4": int((d1 < 1e-4).sum()), "lt1e-3": int((d1 < 1e-3).sum())},
              "body2CentroidSampleToBodySurfaceDistM": {"samples": int(len(seq)), "percentiles": pct(d2),
                                                         "lt1e-6": int((d2 < 1e-6).sum()),
                                                         "lt1e-4": int((d2 < 1e-4).sum())}}
    (out / "layer-conflict.json").write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")
    print("LAYER_CONFLICT", json.dumps(report, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
