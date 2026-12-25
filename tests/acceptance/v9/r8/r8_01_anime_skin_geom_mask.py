"""Refine anime old-body hiding: within the main skin label shell, hide only faces
close to the fitted Kanade trunk surface. White fused garment/trim pieces that
happen to sit in that shell but are farther from the body are kept visible."""
import argparse, json, sys
from pathlib import Path
import bpy
import numpy as np
from mathutils.kdtree import KDTree

if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser()
ap.add_argument("--labels", required=True); ap.add_argument("--components", required=True)
ap.add_argument("--body-npz", required=True); ap.add_argument("--neck-z", type=float, default=0.31)
ap.add_argument("--threshold", type=float, default=0.02); ap.add_argument("--out", required=True)
args = ap.parse_args()
obj = next(o for o in bpy.data.objects if o.type == "MESH"); me = obj.data
nv = len(me.vertices); nf = len(me.polygons)
co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
mw = np.array(obj.matrix_world, dtype=np.float64)
p = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
starts = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
totals = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_total", totals)
assert np.all(totals == 3)
tris = loops[starts[:, None] + np.arange(3)[None, :]]
labels = np.load(args.labels)["labels"]
assert len(labels) == nf
sc = np.load(args.components); sel = sc["selectedFaces"]; fr = sc["faceRoots"]
vals, cnts = np.unique(fr, return_counts=True); mainroot = int(vals[np.argmax(cnts)])
fullroot = np.full(nf, -1, dtype=np.int64); fullroot[sel] = fr
cent = p[tris].mean(axis=1)
root_below = (fullroot == mainroot) & (cent[:, 2] < args.neck_z)
ids = np.where(root_below)[0]
body = np.load(args.body_npz)["vertices"].astype(np.float64)
kd = KDTree(len(body))
for j, q in enumerate(body.tolist()):
    kd.insert((q[0], q[1], q[2]), j)
kd.balance()
d = np.empty(len(ids), dtype=np.float64)
for k, fi in enumerate(ids.tolist()):
    c = cent[fi]; d[k] = kd.find((float(c[0]), float(c[1]), float(c[2])))[2]
hide = np.zeros(nf, dtype=np.bool_); hide[ids[d <= args.threshold]] = True
out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
np.save(out, hide)
vals_q = np.percentile(d, [0, 10, 25, 50, 60, 70, 75, 80, 90, 95, 100]).tolist()
rep = {"facesMainRootBelowNeck": len(ids), "thresholdM": args.threshold, "hiddenFaces": int(hide.sum()),
       "keptMainRootBelowNeck": int(len(ids) - hide.sum()), "distanceQuantiles": vals_q}
out.with_suffix(".json").write_text(json.dumps(rep, indent=2), encoding="utf-8"); print("ANIME_GEOM_MASK", json.dumps(rep), flush=True)
