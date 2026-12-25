"""Read R7 final merged label0 skin / label2 clothing extents by Z band (read-only)."""
import argparse
import json
from pathlib import Path
import sys

import bpy
import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    obj = next(o for o in bpy.data.objects if o.type == "MESH"); me = obj.data
    nv = len(me.vertices); nf = len(me.polygons)
    co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    mw = np.array(obj.matrix_world, dtype=np.float64)
    p = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    l = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", l)
    s = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_start", s)
    labels = np.load(args.labels)["labels"]
    tri = l[s[:, None] + np.arange(3)[None, :]]
    report = {"source": bpy.data.filepath, "parts": {}}
    lo, hi = float(p[:, 2].min()), float(p[:, 2].max())
    edges = np.linspace(lo, hi, 21)
    for name, lab in (("SKIN", 0), ("CLOTHING", 2), ("HAIR", 1)):
        vids = np.unique(tri[labels == lab])
        q = p[vids]
        rows = []
        for a, b in zip(edges[:-1], edges[1:]):
            m = (q[:, 2] >= a) & (q[:, 2] < b)
            if not m.any():
                rows.append({"z0": float(a), "z1": float(b), "count": 0}); continue
            v = q[m]
            row = {"z0": float(a), "z1": float(b), "count": int(m.sum()),
                   "yMin": float(v[:, 1].min()), "yMax": float(v[:, 1].max()),
                   "yP01": float(np.percentile(v[:, 1], 1)), "yP99": float(np.percentile(v[:, 1], 99)),
                   "xMin": float(v[:, 0].min()), "xMax": float(v[:, 0].max())}
            rows.append(row)
        report["parts"][name] = {"vertices": int(len(vids)), "bands": rows}
    Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")
    for name in ("SKIN", "CLOTHING"):
        print("PROFILE", name, flush=True)
        for r in report["parts"][name]["bands"]:
            if r["count"]:
                print(f"  z {r['z0']:.3f}..{r['z1']:.3f}: y[{r['yMin']:.3f},{r['yMax']:.3f}] x[{r['xMin']:.3f},{r['xMax']:.3f}] n={r['count']}", flush=True)


if __name__ == "__main__":
    main()
