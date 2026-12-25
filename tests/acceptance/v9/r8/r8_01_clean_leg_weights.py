"""Remove leg-chain weights from hair/clothing/ornaments (especially long skirt),
transferring the same weight mass to pelvis/upper body. Body skin and shoes keep
their original leg weights. Diagnostic for a clean leg-lift with static skirt."""
import argparse, sys, time
from pathlib import Path
import bpy, numpy as np
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--labels", required=True); ap.add_argument("--out", required=True); args = ap.parse_args()
obj=bpy.data.objects["R7AnimeMerged"]; me=obj.data; nv=len(me.vertices); nf=len(me.polygons)
names={vg.index:vg.name for vg in obj.vertex_groups}
def find(prefs):
    for p in prefs:
        for i,n in names.items():
            if n==p or p in n: return i
    raise RuntimeError(prefs)
upper_gid=find(["+上半身"]); pelvis_gid=find(["+下半身","下半身"])
leg_gids={vg.index for vg in obj.vertex_groups if any(t in vg.name for t in ("足","ひざ","つま先","足首"))}
labels=np.load(args.labels)["labels"]
loops=np.empty(len(me.loops),dtype=np.int32); me.loops.foreach_get("vertex_index",loops); tris=loops.reshape(-1,3)
co=np.empty(nv*3,dtype=np.float32); me.vertices.foreach_get("co",co); z=co.reshape(-1,3)[:,2]
votes=np.zeros((nv,5),dtype=np.int16)
for lab in range(5):
    ids=tris[labels==lab].ravel()
    if len(ids): votes[:,lab]+=np.bincount(ids,minlength=nv).astype(np.int16)
vclass=votes.argmax(axis=1)
selmask=np.isin(vclass,[1,2,4]) & (z<0.32)
rm={gid:[] for gid in leg_gids}; add_upper=[]; add_pel=[]; total=0.0; cnt=0
for v in me.vertices:
    vi=v.index
    if not selmask[vi]: continue
    rmw=0.0
    for ge in v.groups:
        if ge.group in leg_gids and ge.weight>1e-7:
            rm[ge.group].append(vi); rmw+=ge.weight
    if rmw<=1e-7: continue
    cnt+=1; total+=rmw
    (add_upper if z[vi]>0.14 else add_pel).append((vi,rmw))
t0=time.monotonic()
for gid,vs in rm.items():
    if vs: obj.vertex_groups[gid].remove(vs)
def add_transfer(items,vg):
    buckets={}
    for vi,w in items: buckets.setdefault(round(w,6),[]).append(vi)
    for w,ids in buckets.items(): vg.add(ids,w,"ADD")
add_transfer(add_upper,obj.vertex_groups[upper_gid]); add_transfer(add_pel,obj.vertex_groups[pelvis_gid])
print("LEG_WEIGHT_CLEAN affectedVerts",cnt,"removedMass",round(total,1),"upper",len(add_upper),"pelvis",len(add_pel),"legGids",len(leg_gids),flush=True)
bpy.ops.wm.save_as_mainfile(filepath=args.out,check_existing=False,compress=False)
print("LEG_CLEAN_SAVED",args.out,flush=True)
