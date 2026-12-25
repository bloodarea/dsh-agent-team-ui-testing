"""Local wrist-topology repair on the exported fitted body (in-memory copy only).
Deletes the 6-10 micro-sliver faces adjacent to the 6 triple edges at the wrists
and fills the resulting small holes, preserving the existing vertices/weights.
"""
import argparse
import json
from pathlib import Path
import sys

import bpy
import bmesh
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument("--line", required=True)
ap.add_argument("--fit-dir", default="E:/DSH-R8-20261224/fit")
ap.add_argument("--out", required=True)
args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
fit_dir = Path(args.fit_dir)
src = fit_dir / f"kanade_fitted_{args.line}.npz"
d = np.load(src, allow_pickle=True)
V = d["vertices"].astype(np.float32); T = d["triangles"].astype(np.int32)
W = d["weights"]; groups = d["weightGroupNames"]
me = bpy.data.meshes.new("FitRepairMesh")
me.vertices.add(len(V)); me.vertices.foreach_set("co", V.ravel())
me.loops.add(len(T) * 3); me.loops.foreach_set("vertex_index", T.ravel())
me.polygons.add(len(T)); me.polygons.foreach_set("loop_start", (np.arange(len(T), dtype=np.int32) * 3))
me.polygons.foreach_set("loop_total", np.full(len(T), 3, dtype=np.int32)); me.update(calc_edges=True)
ob = bpy.data.objects.new("FitRepairObj", me); bpy.context.scene.collection.objects.link(ob)
bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table(); bm.edges.ensure_lookup_table(); bm.faces.ensure_lookup_table()
bad_edges = [e for e in bm.edges if len(e.link_faces) > 2 and max(abs(v.co.y) for v in e.verts) > 0.1 and max(v.co.z for v in e.verts) < 0.06]
bad_faces = {f for e in bad_edges for f in e.link_faces}
n_bad_edges = len(bad_edges); n_bad_faces = len(bad_faces)
print("WRIST_BAD", n_bad_edges, n_bad_faces, flush=True)
bmesh.ops.delete(bm, geom=list(bad_faces), context="FACES")
# Remove any leftover wire edges in the same wrist zone, then find boundary loops.
wire = [e for e in bm.edges if e.is_wire and max(abs(v.co.y) for v in e.verts) > 0.1 and max(v.co.z for v in e.verts) < 0.06]
if wire:
    bmesh.ops.delete(bm, geom=wire, context="EDGES")
boundary = [e for e in bm.edges if e.is_boundary and max(abs(v.co.y) for v in e.verts) > 0.1 and max(v.co.z for v in e.verts) < 0.06]
print("WRIST_BOUNDARY_AFTER_DELETE", len(boundary), flush=True)
res = bmesh.ops.holes_fill(bm, edges=boundary, sides=0)
print("WRIST_FILL_FACES", len(res.get("faces", [])), flush=True)
# Clean any verts that became isolated by face deletion, only if they are in wrist zone.
loose = [v for v in bm.verts if not v.link_faces and max(abs(v.co.y) for v in [v]) > 0.1 and v.co.z < 0.06]
if loose:
    bmesh.ops.delete(bm, geom=loose, context="VERTS")
bm.verts.ensure_lookup_table(); bm.edges.ensure_lookup_table(); bm.faces.ensure_lookup_table()
print("WRIST_POST", "verts", len(bm.verts), "faces", len(bm.faces), "nonmanifold", sum(1 for e in bm.edges if not e.is_manifold), "boundary", sum(1 for e in bm.edges if e.is_boundary), flush=True)
# Export in current index order. Vertices must be unchanged for weights to stay aligned.
if len(bm.verts) != len(V):
    raise RuntimeError(f"repair changed vertex count {len(V)} -> {len(bm.verts)}; weights would need interpolation")
co = np.empty(len(bm.verts) * 3, dtype=np.float32)
for i, v in enumerate(bm.verts):
    co[i * 3:i * 3 + 3] = v.co
faces = [tuple(v.index for v in f.verts) for f in bm.faces if len(f.verts) == 3]
if len(faces) != len(bm.faces):
    raise RuntimeError("repair produced non-triangle faces")
T2 = np.asarray(faces, dtype=np.int32)
out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
np.savez_compressed(out, vertices=co.reshape(-1, 3).astype(np.float32), triangles=T2, weights=W, weightGroupNames=groups, armWeight=d["armWeight"])
print("WRIST_REPAIR_SAVED", str(out), "faces", len(T2), flush=True)
