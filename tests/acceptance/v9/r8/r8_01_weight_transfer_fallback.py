"""Conservative v1 cleanup: on hair/shoes/ornaments and low skirt petals,
move arm-chain weight mass to a fallback bone (head for hair, pelvis for the
rest) instead of deleting it. Total weight stays intact; sleeves/hands/body
keep v1's original zero-spike weights."""
import argparse, sys, time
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
    raise RuntimeError(prefs)
head_gid = find_group(["頭", "head", "Head"]); pelvis_gid = find_group(["+下半身", "下半身"])
arm_gids = {vg.index for vg in obj.vertex_groups if any(t in vg.name for t in ("腕", "ひじ", "手首", "手捩", "指"))}
labels = np.load(args.labels)["labels"]
loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops); tris = loops.reshape(-1, 3)
co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co); z = co.reshape(-1, 3)[:, 2]
votes = np.zeros((nv, 5), dtype=np.int16)
for lab in range(5):
    ids = tris[labels == lab].ravel()
    if len(ids): votes[:, lab] += np.bincount(ids, minlength=nv).astype(np.int16)
vclass = votes.argmax(axis=1)
# Select conservative regions: hair/shoes/ornaments or low clothing.
selmask = np.isin(vclass, [1, 3, 4]) | ((vclass == 2) & (z < 0.035))
to_remove = {gid: [] for gid in arm_gids}; head_add = []; pel_add = []
byclass = {}; total_rm = 0.0
for v in me.vertices:
    vi = v.index
    if not selmask[vi]: continue
    rmw = 0.0
    for ge in v.groups:
        if ge.group in arm_gids and ge.weight > 1e-7:
            to_remove[ge.group].append(vi); rmw += ge.weight
    if rmw <= 1e-7: continue
    total_rm += rmw
    if vclass[vi] == 1:
        head_add.append((vi, rmw))
    else:
        pel_add.append((vi, rmw))
    cl = int(vclass[vi]); byclass[cl] = byclass.get(cl, 0) + 1
t0 = time.monotonic()
for gid, ids in to_remove.items():
    if ids: obj.vertex_groups[gid].remove(ids)
hg = obj.vertex_groups[head_gid]; pg = obj.vertex_groups[pelvis_gid]
# add in batches grouped by exact weight rounded to 1e-6 (weights varying; use REPLACE after read existing)
def add_transfer(items, vg):
    # REPLACE on an existing group would overwrite, so use ADD.
    # group by rounded weight to bound number of API calls.
    buckets = {}
    for vi, w in items: buckets.setdefault(round(w, 6), []).append(vi)
    for w, ids in buckets.items(): vg.add(ids, w, "ADD")
add_transfer(head_add, hg); add_transfer(pel_add, pg)
print("TRANSFER_FALLBACK", "selected", int(selmask.sum()), "headVerts", len(head_add), "pelvisVerts", len(pel_add), "byClass", byclass, "totalRemovedWeightMass", round(total_rm,1), "sec", round(time.monotonic()-t0,1), flush=True)
bpy.ops.wm.save_as_mainfile(filepath=args.out, check_existing=False, compress=False)
print("TRANSFER_FALLBACK_SAVED", args.out, flush=True)
