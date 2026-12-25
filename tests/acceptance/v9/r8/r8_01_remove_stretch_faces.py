"""Data-driven removal of the thin old-skin/glove strips that spike on an elbow
bend: evaluate the R7 mesh at ひじ.L=25deg, find edges stretched strongly
(posed length > 1.5x rest + 2mm), and mark all faces touching those vertices
as transparent (material_index=1, the existing hidden-face slot). Rest is saved."""
import argparse, sys, math, time
from pathlib import Path
import bpy, numpy as np
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("--ratio", type=float, default=1.5); args = ap.parse_args()
scene = bpy.context.scene
obj = bpy.data.objects["R7AnimeMerged"]; me = obj.data; arm = bpy.data.objects["Kanade-Original-Skin-Base_arm"]
nv = len(me.vertices); nf = len(me.polygons)
co0 = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co0); co0 = co0.reshape(-1, 3).astype(np.float64)
for pb in arm.pose.bones: pb.rotation_euler = (0, 0, 0)
pb = arm.pose.bones["ひじ.L"]; pb.rotation_mode = "XYZ"; pb.rotation_euler = (0, 0, math.radians(25)); bpy.context.view_layer.update()
dg = bpy.context.evaluated_depsgraph_get(); ev = obj.evaluated_get(dg); em = ev.to_mesh()
cp = np.empty(len(em.vertices) * 3, dtype=np.float32); em.vertices.foreach_get("co", cp); cp = cp.reshape(-1, 3).astype(np.float64)
ev.to_mesh_clear()
print("EVAL_VERTS", len(cp), len(co0), flush=True)
e = np.empty(len(me.edges) * 2, dtype=np.int32); me.edges.foreach_get("vertices", e); e = e.reshape(-1, 2)
vbad = np.zeros(nv, dtype=bool); bad_edges = 0
step = 1500000
for i in range(0, len(e), step):
    a = e[i:i+step, 0]; b = e[i:i+step, 1]
    rl = np.linalg.norm(co0[a] - co0[b], axis=1); pl = np.linalg.norm(cp[a] - cp[b], axis=1)
    bad = (pl > args.ratio * rl + 0.002) & (pl > 0.006)
    bad_edges += int(bad.sum())
    if bad.any():
        vbad[a[bad]] = True; vbad[b[bad]] = True
print("BAD_EDGES", bad_edges, "BAD_VERTS", int(vbad.sum()), flush=True)
loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops); tris = loops.reshape(-1, 3)
face_bad = vbad[tris].any(axis=1)
mi = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("material_index", mi)
hidden_before = int((mi == 1).sum()); newly = face_bad & (mi != 1)
mi[newly] = 1; me.polygons.foreach_set("material_index", mi); me.update()
print("BAD_FACES_TOUCHING", int(face_bad.sum()), "NEWLY_HIDDEN", int(newly.sum()), "hidden_before", hidden_before, flush=True)
# reset pose to rest, save
pb.rotation_euler = (0, 0, 0); bpy.context.view_layer.update()
bpy.ops.wm.save_as_mainfile(filepath=args.out, check_existing=False, compress=False)
print("STRETCH_FACES_SAVED", args.out, flush=True)
