"""Write the local 6mm graph-Laplacian solution from solved_weights6.npz back
to v9's R7AnimeMerged: all old weights of the 102,454 unknown vertices are
replaced by the solved continuous 24-group weights (rounded to 1e-3 buckets)."""
import argparse, sys, time
from pathlib import Path
import bpy, numpy as np
if "--" in sys.argv:
    i=sys.argv.index("--"); sys.argv=[sys.argv[0]]+sys.argv[i+1:]
ap=argparse.ArgumentParser(); ap.add_argument("--solved",required=True); ap.add_argument("--out",required=True); args=ap.parse_args()
d=np.load(args.solved); U=d["U"]; Ui=d["Ui"]; gl=d["globalGroupIds"]; W=d["weights"]
obj=bpy.data.objects["R7AnimeMerged"]; me=obj.data; nv=len(me.vertices); names={vg.index:vg.name for vg in obj.vertex_groups}
sel=set(U.tolist()); print("APPLY_LAPLACE U",len(U),"R",len(d["R"]),"groups",len(gl),flush=True)
t0=time.monotonic(); rm={}
for v in me.vertices:
    if v.index not in sel: continue
    for ge in v.groups:
        if ge.weight>1e-8: rm.setdefault(ge.group,[]).append(v.index)
for gid,vs in rm.items(): obj.vertex_groups[gid].remove(vs)
print("OLD_WEIGHTS_REMOVED",sum(len(v) for v in rm.values()),"groups",len(rm),"s",round(time.monotonic()-t0,1),flush=True)
Wsub=W[Ui]  # rows aligned with U order
total_added=0; buckets_total=0; nonzero=0
for j,gid in enumerate(gl.tolist()):
    ww=Wsub[:,j]; idx=np.where(ww>5e-4)[0]
    if len(idx)==0: continue
    vg=obj.vertex_groups[gid]; rounded=np.round(ww[idx],3); nonzero+=len(idx)
    order=np.argsort(rounded); ws=rounded[order]; ids=U[idx[order]]
    cuts=np.r_[0,np.where(np.diff(ws)!=0)[0]+1,len(ws)]
    for a,b in zip(cuts[:-1],cuts[1:]):
        vv=ids[a:b].tolist(); wt=float(ws[a]); vg.add(vv,wt,"REPLACE"); beds=1
    buckets_total += len(cuts)-1; total_added += len(idx)
print("NEW_WEIGHTS_ADDED entries",total_added,"buckets",buckets_total,"sec",round(time.monotonic()-t0,1),flush=True)
bpy.ops.wm.save_as_mainfile(filepath=args.out,check_existing=False,compress=False)
print("LAPLACE_WEIGHTS_SAVED",args.out,flush=True)
