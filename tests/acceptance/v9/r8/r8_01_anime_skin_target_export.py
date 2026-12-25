"""Export the world-space vertices of the old R7 main skin shell below neck
(the faces proven by the green test to be the reference skin surface)."""
import argparse
import sys
from pathlib import Path
import bpy
import numpy as np
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--labels", required=True); ap.add_argument("--components", required=True); ap.add_argument("--out", required=True)
args = ap.parse_args()
ob = next(o for o in bpy.data.objects if o.type == "MESH"); me = ob.data
nv = len(me.vertices); nf = len(me.polygons)
co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
mw = np.array(ob.matrix_world, dtype=np.float64); p = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
starts = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
tri = loops[starts[:, None] + np.arange(3)[None, :]]
sc = np.load(args.components); sel = sc["selectedFaces"]; fr = sc["faceRoots"]; vals, cnts = np.unique(fr, return_counts=True); mainroot = int(vals[np.argmax(cnts)])
fullroot = np.full(nf, -1, dtype=np.int64); fullroot[sel] = fr
cent = p[tri].mean(1)
mask = (fullroot == mainroot) & (cent[:, 2] < 0.31)
vids = np.unique(tri[mask]); pts = p[vids]
np.save(args.out, pts.astype(np.float32))
print("SKIN_TARGET", len(pts), "verts from", int(mask.sum()), "faces; bbox", pts.min(0).round(3).tolist(), pts.max(0).round(3).tolist(), flush=True)
