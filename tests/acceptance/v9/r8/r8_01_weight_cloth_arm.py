"""Clothing-only arm cleanup: garment (label CLOTHING) vertices take one arm
bone by height band, never the hand bone; this keeps long cuff ribbons on the
forearm as a whole instead of spanning elbow/wrist/hand."""
import argparse, sys, time
from pathlib import Path
import bpy, numpy as np
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--labels", required=True); ap.add_argument("--out", required=True); args = ap.parse_args()
obj = bpy.data.objects["R7AnimeMerged"]; me = obj.data; nv = len(me.vertices); nf = len(me.polygons)
labels = np.load(args.labels)["labels"]
loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops); tris = loops.reshape(-1, 3)
votes = np.zeros((nv, 5), dtype=np.int32)
for lab in range(5):
    ids = tris[labels == lab].ravel()
    if len(ids): votes[:, lab] += np.bincount(ids, minlength=nv).astype(np.int32)
vclass = votes.argmax(axis=1).astype(np.uint8)
co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
arm_gids = {vg.index for vg in obj.vertex_groups if any(t in vg.name for t in ("腕", "ひじ", "手首", "手捩", "指"))}
# Garment vertices with any current arm influence.
ids = []
for v in me.vertices:
    if vclass[v.index] != 2: continue
    if any(ge.group in arm_gids and ge.weight > 1e-7 for ge in v.groups): ids.append(v.index)
print("CLOTH_ARM_VERTS", len(ids), flush=True)
bytarget = {"腕.L": [], "腕.R": [], "ひじ.L": [], "ひじ.R": []}
for vi in ids:
    side = "L" if co[vi, 1] >= 0 else "R"
    bone = f"腕.{side}" if co[vi, 2] > 0.19 else f"ひじ.{side}"
    bytarget[bone].append(vi)
# Remove old arm influences on these garment vertices.
sel = set(ids); rm = {gid: [] for gid in arm_gids}; t0 = time.monotonic()
for v in me.vertices:
    if v.index not in sel: continue
    for ge in v.groups:
        if ge.group in arm_gids and ge.weight > 1e-7: rm[ge.group].append(v.index)
for gid, vs in rm.items():
    if vs: obj.vertex_groups[gid].remove(vs)
for name, vs in bytarget.items():
    if vs: obj.vertex_groups[name].add(vs, 1.0, "REPLACE")
print("CLOTH_ARM_REBOUND", {k: len(v) for k, v in bytarget.items()}, "removed", sum(len(v) for v in rm.values()), "sec", round(time.monotonic()-t0,1), flush=True)
bpy.ops.wm.save_as_mainfile(filepath=args.out, check_existing=False, compress=False)
print("CLOTH_ARM_SAVED", args.out, flush=True)
