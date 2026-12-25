"""Give fallback weights to zero-weight vertices created by arm-weight cleanup:
HAIR -> head bone; CLOTHING zero -> pelvis; other zero -> pelvis (diagnostic rest/elbow
stage; shoes/hair final binding would need dedicated bones)."""
import argparse, sys, json
from pathlib import Path
import bpy, numpy as np
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--labels", required=True); ap.add_argument("--out", required=True); args = ap.parse_args()
obj = bpy.data.objects["R7AnimeMerged"]; me = obj.data; nv = len(me.vertices); nf = len(me.polygons)
names = {vg.index: vg.name for vg in obj.vertex_groups}
def find_group(prefs):
    for p in prefs:
        for i, n in names.items():
            if n == p or p in n: return i
    raise RuntimeError(f"none of {prefs} found")
head_gid = find_group(["頭", "head", "Head"])
pelvis_gid = find_group(["+下半身", "下半身"])
print("FALLBACK_GROUPS", head_gid, names[head_gid], pelvis_gid, names[pelvis_gid], flush=True)
zero = []
for v in me.vertices:
    if sum(ge.weight for ge in v.groups) < 1e-6: zero.append(v.index)
print("ZERO_WEIGHTS", len(zero), flush=True)
# face-label majority
labels = np.load(args.labels)["labels"]
loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops); tris = loops.reshape(-1, 3)
votes = np.zeros((nv, 5), dtype=np.int16)
for lab in range(5):
    ids = tris[labels == lab].ravel()
    if len(ids): votes[:, lab] += np.bincount(ids, minlength=nv).astype(np.int16)
vclass = votes.argmax(axis=1)
by = {"head": [], "pelvis": []}; counts = {}
for vi in zero:
    cl = int(vclass[vi]); counts[cl] = counts.get(cl, 0) + 1
    by["head" if cl == 1 else "pelvis"].append(vi)
for key, gid in (("head", head_gid), ("pelvis", pelvis_gid)):
    if by[key]: obj.vertex_groups[gid].add(by[key], 1.0, "REPLACE")
print("FALLBACK_ASSIGNED", {k: len(v) for k, v in by.items()}, "zeroByClass", counts, flush=True)
bpy.ops.wm.save_as_mainfile(filepath=args.out, check_existing=False, compress=False)
print("ZERO_FIX_SAVED", args.out, flush=True)
