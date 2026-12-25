"""From v9: keep ALL hair (label 1) stationary relative to upper body on a head
turn: remove head-bone weight from hair and transfer same mass to +上半身.
Face/head skin stays on head; long hair no longer sweeps or tears at a cut."""
import argparse, sys
from pathlib import Path
import bpy, numpy as np
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--labels", required=True); ap.add_argument("--out", required=True); args = ap.parse_args()
obj = bpy.data.objects["R7AnimeMerged"]; me = obj.data; nv = len(me.vertices); nf = len(me.polygons)
names = {vg.index: vg.name for vg in obj.vertex_groups}
def find(prefs):
    for p in prefs:
        for i, n in names.items():
            if n == p or p in n: return i
    raise RuntimeError(prefs)
head_gid = find(["頭", "head", "Head"]); upper_gid = find(["+上半身"])
labels = np.load(args.labels)["labels"]
loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops); tris = loops.reshape(-1, 3)
votes = np.zeros((nv, 5), dtype=np.int16)
for lab in range(5):
    ids = tris[labels == lab].ravel()
    if len(ids): votes[:, lab] += np.bincount(ids, minlength=nv).astype(np.int16)
vclass = votes.argmax(axis=1)
rm = []; add = []; total = 0.0
for v in me.vertices:
    vi = v.index
    if vclass[vi] != 1: continue
    hw = 0.0
    for ge in v.groups:
        if ge.group == head_gid and ge.weight > 1e-7: hw += ge.weight
    if hw <= 1e-7: continue
    rm.append(vi); add.append((vi, hw)); total += hw
obj.vertex_groups[head_gid].remove(rm)
buckets = {}
for vi, w in add: buckets.setdefault(round(w, 4), []).append(vi)
ug = obj.vertex_groups[upper_gid]
for w, ids in buckets.items(): ug.add(ids, w, "ADD")
print("HAIR_STATIC", "affectedHairVerts", len(rm), "removedMass", round(total,1), flush=True)
bpy.ops.wm.save_as_mainfile(filepath=args.out, check_existing=False, compress=False)
print("HAIR_STATIC_SAVED", args.out, flush=True)
