"""From v8: remove head-bone influence from everything outside the upper
head/hair rigid set, transferring that weight mass to upper body (z>0.15)
or pelvis (lower), so turning the head no longer drags collar/skirts/ornaments."""
import argparse, sys, time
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
head_gid = find(["頭", "head", "Head"]); upper_gid = find(["+上半身"]); pelvis_gid = find(["+下半身", "下半身"])
labels = np.load(args.labels)["labels"]
loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops); tris = loops.reshape(-1, 3)
co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co); z = co.reshape(-1, 3)[:, 2]
votes = np.zeros((nv, 5), dtype=np.int16)
for lab in range(5):
    ids = tris[labels == lab].ravel()
    if len(ids): votes[:, lab] += np.bincount(ids, minlength=nv).astype(np.int16)
vclass = votes.argmax(axis=1)
rigid_head = ((vclass == 1) & (z > 0.30)) | ((vclass != 2) & (z > 0.345))
rm = []; add_upper = []; add_pel = []; total = 0.0; affected = 0
for v in me.vertices:
    vi = v.index
    if rigid_head[vi]: continue
    hw = 0.0
    for ge in v.groups:
        if ge.group == head_gid and ge.weight > 1e-7: hw += ge.weight
    if hw <= 1e-7: continue
    rm.append(vi); affected += 1; total += hw
    if z[vi] > 0.15: add_upper.append((vi, hw))
    else: add_pel.append((vi, hw))
obj.vertex_groups[head_gid].remove(rm)
def add_transfer(items, vg):
    buckets = {}
    for vi, w in items: buckets.setdefault(round(w, 6), []).append(vi)
    for w, ids in buckets.items(): vg.add(ids, w, "ADD")
t0 = time.monotonic()
add_transfer(add_upper, obj.vertex_groups[upper_gid]); add_transfer(add_pel, obj.vertex_groups[pelvis_gid])
print("HEAD_CLEAN", "affectedVerts", affected, "toUpper", len(add_upper), "toPelvis", len(add_pel), "removedMass", round(total,1), "sec", round(time.monotonic()-t0,1), flush=True)
bpy.ops.wm.save_as_mainfile(filepath=args.out, check_existing=False, compress=False)
print("HEAD_CLEAN_SAVED", args.out, flush=True)
