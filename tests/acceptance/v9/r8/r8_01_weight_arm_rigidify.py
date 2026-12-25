"""Rebind arm-chain-weighted vertices of the anime R7 mesh deterministically
to the nearest arm segment: upper arm -> 腕, forearm -> ひじ, hand -> 手首.
Removes the crossing/mixture nearest-surface weights that caused elbow spikes."""
import argparse, sys, time
from pathlib import Path
import bpy, numpy as np
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); args = ap.parse_args()
obj = bpy.data.objects["R7AnimeMerged"]; me = obj.data; arm = bpy.data.objects["Kanade-Original-Skin-Base_arm"]
nv = len(me.vertices)
co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3).astype(np.float64)
arm_gids = {vg.index: vg.name for vg in obj.vertex_groups if any(t in vg.name for t in ("腕", "ひじ", "手首", "手捩", "指"))}
# current arm-weighted vertices
sel = []
for v in me.vertices:
    if any(ge.group in arm_gids and ge.weight > 1e-7 for ge in v.groups):
        sel.append(v.index)
sel = np.asarray(sel, dtype=np.int64)
print("ARM_WEIGHTED_VERTS", len(sel), flush=True)
# Rest-pose joints in world/R7 coordinates.
def joint(bone, attr): return np.array(arm.matrix_world @ getattr(arm.pose.bones[bone], attr), dtype=np.float64)
J = {}
for side, up, low in (("L", "腕.L", "ひじ.L"), ("R", "腕.R", "ひじ.R")):
    J[side] = (joint(up, "head"), joint(up, "tail"), joint(low, "tail"))
    print("JOINT", side, J[side], flush=True)
def nearest_on_seg(P, a, b):
    ab = b - a; L2 = float(ab @ ab)
    t = np.clip(((P - a) @ ab) / max(L2, 1e-20), 0.0, 1.0)
    Q = a + t[:, None] * ab
    return Q, t, np.linalg.norm(P - Q, axis=1)
P = co[sel]
best_d = np.full(len(sel), 1e9); best_side = np.empty(len(sel), dtype=object); best_seg = np.empty(len(sel), dtype=np.int8); best_t = np.zeros(len(sel))
for side in ("L", "R"):
    s, e, w = J[side]
    q1, t1, d1 = nearest_on_seg(P, s, e); q2, t2, d2 = nearest_on_seg(P, e, w)
    # distances beyond ends are covered by clamp; both segment projections clamp at elbow
    for seg, (d, t) in enumerate(((d1, t1), (d2, t2))):
        better = d < best_d
        best_d[better] = d[better]; best_side[better] = side; best_seg[better] = seg; best_t[better] = t[better]
# t>0.985 on forearm = hand; else forearm. upper arm segment = 0 -> 腕, forearm/hand = 1 -> ひじ/手首.
target = []
for i, vi in enumerate(sel.tolist()):
    side = best_side[i]; seg = int(best_seg[i]); t = float(best_t[i]); d = float(best_d[i])
    if d > 0.16:  # far from arm centerline: not arm geometry; leave its old weights
        target.append(None); continue
    if seg == 0:
        target.append(f"腕.{side}")
    else:
        target.append(f"手首.{side}" if t > 0.96 else f"ひじ.{side}")
print("TARGET_COUNTS", {k: sum(1 for x in target if x == k) for k in sorted(set(x for x in target if x))}, "left_unchanged", sum(1 for x in target if x is None), flush=True)
# Remove old arm weights from all selected vertices.
rm = {gid: [] for gid in arm_gids}
sel_set = set(sel.tolist())
for v in me.vertices:
    if v.index not in sel_set: continue
    for ge in v.groups:
        if ge.group in arm_gids and ge.weight > 1e-7: rm[ge.group].append(v.index)
t0 = time.monotonic()
for gid, ids in rm.items():
    if ids: obj.vertex_groups[gid].remove(ids)
print("REMOVED", sum(len(v) for v in rm.values()), "sec", round(time.monotonic()-t0,1), flush=True)
# Add deterministic target weights for vertices that were within arm radius.
bytarget = {}
for vi, tgt in zip(sel.tolist(), target):
    if tgt is not None: bytarget.setdefault(tgt, []).append(vi)
for name, ids in bytarget.items():
    vg = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
    vg.add(ids, 1.0, "REPLACE")
print("ADDED", {k: len(v) for k, v in bytarget.items()}, flush=True)
bpy.ops.wm.save_as_mainfile(filepath=args.out, check_existing=False, compress=False)
print("ARM_RIGIDIFY_SAVED", args.out, flush=True)
