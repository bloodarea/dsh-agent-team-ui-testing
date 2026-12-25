"""Export compact HAIR label-1 face vertex indices for connected-component
analysis (which hair pieces are truly separate)."""
import argparse, sys, time
from pathlib import Path
import bpy, numpy as np
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--labels", required=True); ap.add_argument("--out", required=True); args = ap.parse_args()
ob = bpy.data.objects["R7AnimeMerged"]; me = ob.data; nv = len(me.vertices); nf = len(me.polygons)
labels = np.load(args.labels)["labels"]; hairfaces = np.where(labels == 1)[0]
loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops); tris = loops.reshape(-1, 3)
ht = tris[hairfaces]; used = np.unique(ht); remap = np.full(nv, -1, dtype=np.int32); remap[used] = np.arange(len(used), dtype=np.int32)
local_tris = remap[ht]
# undirected edges from triangles
ed = np.concatenate([local_tris[:, [0,1]], local_tris[:, [1,2]], local_tris[:, [2,0]]], axis=0)
ed.sort(axis=1); edges = np.unique(ed, axis=0)
co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co); hco = co.reshape(-1, 3)[used]
np.savez_compressed(args.out, edges=edges, globalIds=used, coords=hco, hairFaceCount=len(hairfaces))
print("HAIR_COMPONENT_EXPORT", "hairFaces", len(hairfaces), "vertices", len(used), "edges", len(edges), flush=True)
