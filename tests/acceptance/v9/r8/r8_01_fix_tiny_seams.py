"""Weight-only seam unification on v9: for very short edges (<0.0005m) whose
endpoints disagree strongly in head-bone weight, move the non-head endpoint
fully onto 頭 (remove its old groups, add 頭=1). Test whether the sub-mm fused
hair/collar seams stop tearing while keeping rest unchanged."""
import argparse, sys, time
from pathlib import Path
import bpy, numpy as np
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("--max-rest", type=float, default=0.0005); args = ap.parse_args()
obj=bpy.data.objects["R7AnimeMerged"]; me=obj.data; nv=len(me.vertices)
names={vg.index:vg.name for vg in obj.vertex_groups}; head_gid=next(i for i,n in names.items() if n=="頭")
hw=np.zeros(nv,dtype=np.float32)
for v in me.vertices:
    for ge in v.groups:
        if ge.group==head_gid: hw[v.index]=ge.weight; break
co=np.empty(nv*3,dtype=np.float32); me.vertices.foreach_get("co",co); co=co.reshape(-1,3).astype(np.float32)
e=np.empty(len(me.edges)*2,dtype=np.int32); me.edges.foreach_get("vertices",e); e=e.reshape(-1,2)
t0=time.monotonic(); rl=np.empty(len(e),dtype=np.float32)
for s in range(0,len(e),2000000):
    a=e[s:s+2000000,0]; b=e[s:s+2000000,1]; rl[s:s+2000000]=np.linalg.norm(co[a]-co[b],axis=1)
bad=(rl<args.max_rest)&(np.abs(hw[e[:,0]]-hw[e[:,1]])>0.5)
print("TINY_SEAM_EDGES",int(bad.sum()),"sec",round(time.monotonic()-t0,1),flush=True)
be=e[bad]; a=be[:,0]; b=be[:,1]
# Any endpoint with hw<0.5 gets moved to head=1. (If both disagree, low-head side is moved.)
tofix=np.unique(np.concatenate([a[hw[a]<0.5],b[hw[b]<0.5]])).tolist()
print("TO_FIX_VERTS",len(tofix),"hw_hist_low",float(hw[a[hw[a]<.5]].mean()) if (hw[a]<.5).any() else 0,flush=True)
fixset=set(tofix); rm={}
for v in me.vertices:
    if v.index not in fixset: continue
    for ge in v.groups:
        if ge.weight>1e-7: rm.setdefault(ge.group,[]).append(v.index)
for gid,vs in rm.items(): obj.vertex_groups[gid].remove(vs)
obj.vertex_groups[head_gid].add(tofix,1.0,"REPLACE")
print("TINY_SEAM_FIXED","removedEntries",sum(len(v) for v in rm.values()),"newHeadVerts",len(tofix),flush=True)
bpy.ops.wm.save_as_mainfile(filepath=args.out,check_existing=False,compress=False)
print("TINY_SEAM_SAVED",args.out,flush=True)
