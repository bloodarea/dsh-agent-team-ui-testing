"""Smooth the lower/upper hair transition on v9: hair vertices in the z band
[0.16,0.30) get head weight w=smoothstep(z) and upper-body (+上半身) weight 1-w,
replacing their mixed weights. Above .30 stays rigid head; below .16 unchanged."""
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
head_gid = find(["頭", "head", "Head"]); upper_gid = find(["+上半身"])
labels = np.load(args.labels)["labels"]
loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops); tris = loops.reshape(-1, 3)
co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co); z = co.reshape(-1, 3)[:, 2]
votes = np.zeros((nv, 5), dtype=np.int16)
for lab in range(5):
    ids = tris[labels == lab].ravel()
    if len(ids): votes[:, lab] += np.bincount(ids, minlength=nv).astype(np.int16)
vclass = votes.argmax(axis=1)
band = (vclass == 1) & (z >= 0.16) & (z < 0.30)
ids = np.where(band)[0].tolist(); selset = set(ids)
print("HAIR_BLEND_BAND", len(ids), flush=True)
t0 = time.monotonic(); rm = {}
for v in me.vertices:
    if v.index not in selset: continue
    for ge in v.groups:
        if ge.weight > 1e-7: rm.setdefault(ge.group, []).append(v.index)
for gid, vs in rm.items(): obj.vertex_groups[gid].remove(vs)
# weights bucketed per vertex
headb = {}; upperb = {}
for vi in ids:
    t = (z[vi] - 0.16) / 0.14; t = min(max(t, 0.0), 1.0); w = t*t*(3-2*t)
    wh = round(w, 3); wu = round(1.0 - wh, 3)
    if wh > 0: headb.setdefault(wh, []).append(vi)
    if wu > 0: upperb.setdefault(wu, []).append(vi)
hg = obj.vertex_groups[head_gid]; ug = obj.vertex_groups[upper_gid]
for w, vs in headb.items(): hg.add(vs, w, "REPLACE")
for w, vs in upperb.items(): ug.add(vs, w, "REPLACE")
print("HAIR_BLEND_ASSIGNED", "headBuckets", len(headb), "upperBuckets", len(upperb), "removedEntries", sum(len(v) for v in rm.values()), "sec", round(time.monotonic()-t0,1), flush=True)
bpy.ops.wm.save_as_mainfile(filepath=args.out, check_existing=False, compress=False)
print("HAIR_BLEND_SAVED", args.out, flush=True)
