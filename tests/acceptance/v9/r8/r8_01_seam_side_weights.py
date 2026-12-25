"""On v13 (after per-face edge split), give split border copies side-consistent
weights: vertices whose incident faces are all HAIR -> 頭=1; vertices whose
incident faces are all non-HAIR -> remove 頭 weight and transfer its mass to the
largest existing non-head group or +上半身 if none. Mixed-incidence vertices stay."""
import argparse, sys, time
from pathlib import Path
import bpy, numpy as np
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--labels", required=True); ap.add_argument("--out", required=True); ap.add_argument("--fix-hair", action="store_true"); args = ap.parse_args()
obj=bpy.data.objects["R7AnimeMerged"]; me=obj.data; nv=len(me.vertices); nf=len(me.polygons)
names={vg.index:vg.name for vg in obj.vertex_groups}; head_gid=next(i for i,n in names.items() if n=="頭"); upper_gid=next(i for i,n in names.items() if n=="+上半身")
labels=np.load(args.labels)["labels"]
loops=np.empty(len(me.loops),dtype=np.int32); me.loops.foreach_get("vertex_index",loops); tris=loops.reshape(-1,3)
votes=np.zeros((nv,5),dtype=np.int32)
for lab in range(5):
    ids=tris[labels==lab].ravel()
    if len(ids): votes[:,lab]+=np.bincount(ids,minlength=nv).astype(np.int32)
hair_votes=votes[:,1]; nonhair=votes.sum(1)-hair_votes
pure_hair=(hair_votes>0)&(nonhair==0); pure_nonhair=(hair_votes==0)&(nonhair>0)
print("SIDE_CLASSIFIER pureHair",int(pure_hair.sum()),"pureNonHair",int(pure_nonhair.sum()),"mixed",int(nv-pure_hair.sum()-pure_nonhair.sum()),flush=True)
to_head=[]; to_non=[]; hfix=0.0
for v in me.vertices:
    vi=v.index
    hw=0.0; best=(0.0,None)
    for ge in v.groups:
        if ge.group==head_gid: hw=ge.weight
        elif ge.weight>best[0]: best=(ge.weight,ge.group)
    if args.fix_hair and pure_hair[vi] and hw<0.999: to_head.append(vi)
    elif pure_nonhair[vi] and hw>1e-7: to_non.append((vi,hw,best[1])); hfix+=hw
print("SIDE_FIX toHead",len(to_head),"toNonHead",len(to_non),"headMass",round(hfix,1),flush=True)
if to_head:
    # remove their old weights; go through groups lists
    s=set(to_head); rm={}
    for v in me.vertices:
        if v.index not in s: continue
        for ge in v.groups:
            if ge.weight>1e-7: rm.setdefault(ge.group,[]).append(v.index)
    for gid,vs in rm.items(): obj.vertex_groups[gid].remove(vs)
    obj.vertex_groups[head_gid].add(to_head,1.0,"REPLACE")
if to_non:
    obj.vertex_groups[head_gid].remove([x[0] for x in to_non])
    buckets={}; fallback=[]
    for vi,w,gid in to_non:
        if gid is None: fallback.append((vi,w))
        else: buckets.setdefault((gid,round(w,5)),[]).append(vi)
    for (gid,w),vs in buckets.items(): obj.vertex_groups[gid].add(vs,w,"ADD")
    for wb in sorted(set(round(w,5) for _,w in fallback)):
        ids=[vi for vi,w in fallback if round(w,5)==wb]; obj.vertex_groups[upper_gid].add(ids,wb,"ADD")
print("SIDE_FIX_APPLIED",flush=True)
bpy.ops.wm.save_as_mainfile(filepath=args.out,check_existing=False,compress=False)
print("SEAM_SIDE_SAVED",args.out,flush=True)
