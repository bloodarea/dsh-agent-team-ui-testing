"""Blender/bmesh weld-aware wrist repair: weld UV-split vertices by position,
delete the micro-sliver faces on the wrist triple edges, then holes_fill only
the wrist-zone boundary edges. Preserves vertex order/weights (no new verts)."""
import argparse
import sys
from pathlib import Path
import json
from collections import Counter
import bpy, bmesh
import numpy as np

if "--" in sys.argv:
    idx = sys.argv.index("--")
    sys.argv = [sys.argv[0]] + sys.argv[idx + 1:]
ap = argparse.ArgumentParser()
ap.add_argument("--line", required=True); ap.add_argument("--fit-dir", default="E:/DSH-R8-20261224/fit"); ap.add_argument("--out", required=True)
args = ap.parse_args(); fit_dir = Path(args.fit_dir)
d = np.load(fit_dir / f"kanade_fitted_{args.line}.npz", allow_pickle=True)
V = d["vertices"].astype(np.float64); T = d["triangles"].astype(np.int64)
W = d["weights"].astype(np.float64); AW = d["armWeight"].astype(np.float64); groups = d["weightGroupNames"]
q = np.round(V, 5); uniq, inv = np.unique(q, axis=0, return_inverse=True); inv = inv.astype(np.int64)
cnt = np.bincount(inv, minlength=len(uniq)).astype(np.float64)
sumv = np.zeros((len(uniq), 3)); np.add.at(sumv, inv, V); Vw = sumv / cnt[:, None]
order = np.argsort(inv, kind="stable"); first = np.full(len(uniq), -1, dtype=np.int64); first[inv[order]] = order
Ww = W[first]; AWw = AW[first]
tw = inv[T]; good = (tw[:, 0] != tw[:, 1]) & (tw[:, 1] != tw[:, 2]) & (tw[:, 0] != tw[:, 2]); tw = tw[good].astype(np.int32)
# unique triangles
seen = set(); keep = []
for i, row in enumerate(tw.tolist()):
    s = tuple(sorted(row))
    if s not in seen: seen.add(s); keep.append(i)
tw = tw[np.asarray(keep, dtype=np.int64)]
me = bpy.data.meshes.new("WeldWristMesh"); me.vertices.add(len(Vw)); me.vertices.foreach_set("co", Vw.astype(np.float32).ravel())
me.loops.add(len(tw) * 3); me.loops.foreach_set("vertex_index", tw.ravel())
me.polygons.add(len(tw)); me.polygons.foreach_set("loop_start", (np.arange(len(tw), dtype=np.int32) * 3)); me.polygons.foreach_set("loop_total", np.full(len(tw), 3, dtype=np.int32)); me.update(calc_edges=True)
ob = bpy.data.objects.new("WeldWristObj", me); bpy.context.scene.collection.objects.link(ob)
bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table(); bm.edges.ensure_lookup_table(); bm.faces.ensure_lookup_table()
bad_edges = [e for e in bm.edges if len(e.link_faces) > 2 and max(abs(v.co.y) for v in e.verts) > 0.1 and max(v.co.z for v in e.verts) < 0.06]
bad_faces = {f for e in bad_edges for f in e.link_faces}
print("WELD_BAD", len(bad_edges), len(bad_faces), flush=True)
bmesh.ops.delete(bm, geom=list(bad_faces), context="FACES")
boundary = [e for e in bm.edges if e.is_boundary and max(abs(v.co.y) for v in e.verts) > 0.1 and max(v.co.z for v in e.verts) < 0.06]
print("WELD_WRIST_BOUNDARY", len(boundary), flush=True)
res = bmesh.ops.holes_fill(bm, edges=boundary, sides=0)
print("WELD_FILL", len(res.get("faces", [])), flush=True)
print("WELD_POST", "verts", len(bm.verts), "faces", len(bm.faces), "edgesWithGt2Faces", sum(1 for e in bm.edges if len(e.link_faces)>2), "boundary", sum(1 for e in bm.edges if e.is_boundary), flush=True)
# bmesh removed two isolated welded vertices that only belonged to removed slivers;
# map every surviving vertex back to its welded input index by exact rounded position.
from mathutils.kdtree import KDTree
kd = KDTree(len(Vw))
for i, p in enumerate(Vw.tolist()):
    kd.insert((p[0], p[1], p[2]), i)
kd.balance()
orig_ids = np.array([kd.find((float(v.co.x), float(v.co.y), float(v.co.z)))[1] for v in bm.verts], dtype=np.int64)
order = np.argsort(orig_ids); rank = np.empty(len(order), dtype=np.int64); rank[order] = np.arange(len(order))
Vout = Vw[orig_ids[order]]; Wout = Ww[orig_ids[order]]; AWout = AWw[orig_ids[order]]
tri_out = []; face_sizes = Counter()
for f in bm.faces:
    face_sizes[len(f.verts)] += 1
    vs = [int(rank[v.index]) for v in f.verts]
    for k in range(1, len(vs) - 1):
        tri_out.append((vs[0], vs[k], vs[k + 1]))
Tnew = np.asarray(tri_out, dtype=np.int32)
out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
np.savez_compressed(out, vertices=Vout.astype(np.float32), triangles=Tnew, weights=Wout.astype(np.float32), weightGroupNames=groups, armWeight=AWout.astype(np.float32))
rep = {"line": args.line, "weldedVertsInput": int(len(Vw)), "badEdges": len(bad_edges), "badFaces": len(bad_faces), "wristBoundaryBeforeFill": len(boundary), "fillFaces": len(res.get("faces", [])), "fillFaceSizeHistogramBeforeTriangulation": dict(face_sizes), "finalVerts": int(len(Vout)), "droppedIsolatedVerts": int(len(Vw)-len(Vout)), "finalFaces": int(len(Tnew)), "finalEdgesWithGt2FacesBeforeTri": sum(1 for e in bm.edges if len(e.link_faces)>2), "finalBoundaryBeforeTri": sum(1 for e in bm.edges if e.is_boundary)}
out.with_suffix(".json").write_text(json.dumps(rep, indent=2), encoding="utf-8"); print("WELD_WRIST_FIX", json.dumps(rep), flush=True)
