"""Fill any remaining small boundary loop below the neck on the welded/repaired trunk."""
import argparse
import sys
import json
from pathlib import Path
from collections import Counter
import bpy, bmesh
import numpy as np
from mathutils.kdtree import KDTree

if "--" in sys.argv:
    idx = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[idx + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--line", required=True); ap.add_argument("--fit-dir", required=True); ap.add_argument("--out", required=True)
args = ap.parse_args(); fit_dir = Path(args.fit_dir)
d = np.load(fit_dir / f"kanade_fitted_{args.line}.npz", allow_pickle=True)
V = d["vertices"].astype(np.float32); T = d["triangles"].astype(np.int32)
W = d["weights"].astype(np.float32); AW = d["armWeight"].astype(np.float32); groups = d["weightGroupNames"]
me = bpy.data.meshes.new("FillMesh"); me.vertices.add(len(V)); me.vertices.foreach_set("co", V.ravel())
me.loops.add(len(T) * 3); me.loops.foreach_set("vertex_index", T.ravel()); me.polygons.add(len(T))
me.polygons.foreach_set("loop_start", (np.arange(len(T), dtype=np.int32) * 3)); me.polygons.foreach_set("loop_total", np.full(len(T), 3, dtype=np.int32)); me.update(calc_edges=True)
ob = bpy.data.objects.new("FillObj", me); bpy.context.scene.collection.objects.link(ob)
bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table(); bm.edges.ensure_lookup_table(); bm.faces.ensure_lookup_table()
boundary = [e for e in bm.edges if e.is_boundary and max(v.co.z for v in e.verts) < 0.3]
print("EXTRA_BOUNDARY_BELOW_NECK", len(boundary), flush=True)
before_gt2 = sum(1 for e in bm.edges if len(e.link_faces) > 2)
if boundary:
    res = bmesh.ops.holes_fill(bm, edges=boundary, sides=0)
    print("EXTRA_FILL", len(res.get("faces", [])), Counter(len(f.verts) for f in res.get("faces", [])), flush=True)
print("EXTRA_POST", "verts", len(bm.verts), "faces", len(bm.faces), "edgesGt2", sum(1 for e in bm.edges if len(e.link_faces)>2), "boundary", sum(1 for e in bm.edges if e.is_boundary), flush=True)
if len(bm.verts) != len(V): raise RuntimeError("vertex count changed; cannot keep weights")
# BMesh may reorder no vertices here; verify coordinates match and keep order.
if len(V) and float(np.linalg.norm(np.array([list(bm.verts[i].co) for i in range(len(V))]) - V, axis=1).max()) > 1e-5:
    raise RuntimeError("vertex order changed")
tri_out = []
for f in bm.faces:
    vs = [v.index for v in f.verts]
    for k in range(1, len(vs) - 1): tri_out.append((vs[0], vs[k], vs[k + 1]))
Tnew = np.asarray(tri_out, dtype=np.int32)
out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
np.savez_compressed(out, vertices=V, triangles=Tnew, weights=W, weightGroupNames=groups, armWeight=AW)
rep = {"line": args.line, "inputBoundary": len(boundary), "fillFaces": len(res.get("faces", [])) if boundary else 0, "finalVerts": int(len(V)), "finalTris": int(len(Tnew)), "finalBoundary": sum(1 for e in bm.edges if e.is_boundary), "finalEdgesWithGt2FacesBeforeTri": before_gt2, "finalBoundaryBelowNeck": sum(1 for e in bm.edges if e.is_boundary and max(v.co.z for v in e.verts) < 0.3)}
out.with_suffix(".json").write_text(json.dumps(rep, indent=2), encoding="utf-8"); print("EXTRA_HOLEFILL", json.dumps(rep), flush=True)
