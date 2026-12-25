"""Rigidly bind all anime HAIR vertices and high head/face/ornament vertices
(z>0.34) to the head bone only: remove their old mixed weights and set 頭=1.
This is a conservative diagnostic for a clean simple head turn."""
import argparse, sys, time
from pathlib import Path
import bpy, numpy as np
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--labels", required=True); ap.add_argument("--out", required=True); ap.add_argument("--only-upper-hair", action="store_true"); args = ap.parse_args()
obj = bpy.data.objects["R7AnimeMerged"]; me = obj.data; nv = len(me.vertices); nf = len(me.polygons)
names = {vg.index: vg.name for vg in obj.vertex_groups}; head_gid = next(i for i, n in names.items() if n == "頭")
labels = np.load(args.labels)["labels"]
loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops); tris = loops.reshape(-1, 3)
co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
votes = np.zeros((nv, 5), dtype=np.int16)
for lab in range(5):
    ids = tris[labels == lab].ravel()
    if len(ids): votes[:, lab] += np.bincount(ids, minlength=nv).astype(np.int16)
vclass = votes.argmax(axis=1)
if args.only_upper_hair:
    selmask = ((vclass == 1) & (co[:, 2] > 0.30)) | ((vclass != 2) & (co[:, 2] > 0.345))
else:
    selmask = (vclass == 1) | ((vclass != 2) & (co[:, 2] > 0.34))
ids = np.where(selmask)[0].tolist(); selset = set(ids)
print("HEAD_RIGID_SELECTED", len(ids), "byClass", {int(k): int(v) for k, v in zip(*np.unique(vclass[selmask], return_counts=True))}, flush=True)
rm = {}
t0 = time.monotonic()
for v in me.vertices:
    if v.index not in selset: continue
    for ge in v.groups:
        if ge.weight > 1e-7:
            rm.setdefault(ge.group, []).append(v.index)
for gid, vs in rm.items():
    obj.vertex_groups[gid].remove(vs)
obj.vertex_groups[head_gid].add(ids, 1.0, "REPLACE")
print("HEAD_RIGID_REMOVED_ENTRIES", sum(len(v) for v in rm.values()), "groupsTouched", len(rm), "sec", round(time.monotonic()-t0,1), flush=True)
bpy.ops.wm.save_as_mainfile(filepath=args.out, check_existing=False, compress=False)
print("HEAD_RIGID_SAVED", args.out, flush=True)
