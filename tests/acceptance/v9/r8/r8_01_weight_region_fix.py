"""Region-aware cleanup of the first anime full-character weight transfer.
Arm-chain influences are removed from hair/shoes/ornaments and from low clothing
(skirt petals), while arm/hand skin and sleeves keep them. Other weights stay."""
import argparse, sys, time, json
from pathlib import Path
import bpy
import numpy as np

if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser()
ap.add_argument("--labels", required=True); ap.add_argument("--out", required=True)
args = ap.parse_args()
obj = bpy.data.objects["R7AnimeMerged"]; me = obj.data
nv = len(me.vertices); nf = len(me.polygons)
labels = np.load(args.labels)["labels"]
loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
tris = loops.reshape(-1, 3)
assert len(tris) == nf
# Per-vertex dominant face label (int8).
votes = np.zeros((nv, 5), dtype=np.int32)
for lab in range(5):
    ids = tris[labels == lab].ravel()
    if len(ids): bincount = np.bincount(ids, minlength=nv).astype(np.int32); votes[:, lab] += bincount
vclass = votes.argmax(axis=1).astype(np.uint8)
print("VCLASS", dict(zip(*[x.tolist() for x in np.unique(vclass, return_counts=True)])), flush=True)
co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
# Arm chain groups: Japanese arm/elbow/wrist/hand/finger tokens.
arm_gids = {vg.index for vg in obj.vertex_groups if any(t in vg.name for t in ("腕", "ひじ", "手首", "手捩", "指"))}
print("ARM_GROUPS", len(arm_gids), flush=True)
# Remove arm influence where it is clearly wrong: hair/shoes/ornament, and
# clothing vertices low below the hip line (skirt petals/ruffles).
remove_low_cloth = (vclass == 2) & (co[:, 2] < 0.035)
remove_mask = np.isin(vclass, [1, 3, 4]) | remove_low_cloth
print("REMOVE_MASK", int(remove_mask.sum()), flush=True)
by_group = {gi: [] for gi in arm_gids}
t0 = time.monotonic()
for v in me.vertices:
    if not remove_mask[v.index]: continue
    for ge in v.groups:
        if ge.group in by_group and ge.weight > 1e-7:
            by_group[ge.group].append(v.index)
removed = 0
for gi, ids in by_group.items():
    if ids:
        obj.vertex_groups[gi].remove(ids); removed += len(ids)
print("REMOVED_WEIGHT_ENTRIES", removed, "sec", round(time.monotonic()-t0,1), flush=True)
bpy.ops.wm.save_as_mainfile(filepath=args.out, check_existing=False, compress=False)
print("WEIGHT_REGION_FIX_SAVED", args.out, flush=True)
