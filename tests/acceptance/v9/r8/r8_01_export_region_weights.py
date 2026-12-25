"""Export nonzero skin weights for U∪B region of v9 to compact NPZ."""
import bpy, numpy as np, time
d=np.load("E:/DSH-R8-20261224/fit/laplace-v9/region.npz"); U=d["U"].astype(np.int32); B=d["B"].astype(np.int32)
R=np.unique(np.concatenate([U,B])).astype(np.int32)
obj=bpy.data.objects["R7AnimeMerged"]; me=obj.data; nv=len(me.vertices)
pos=np.full(nv,-1,dtype=np.int32); pos[R]=np.arange(len(R),dtype=np.int32)
row=[];gid=[];ww=[]; t0=time.monotonic()
for v in me.vertices:
    ri=int(pos[v.index])
    if ri<0: continue
    for ge in v.groups:
        if ge.weight>1e-8: row.append(ri); gid.append(ge.group); ww.append(ge.weight)
row=np.asarray(row,dtype=np.int32); gid=np.asarray(gid,dtype=np.int32); ww=np.asarray(ww,dtype=np.float32)
print("REGION_WEIGHTS_EXPORTED","verts",len(R),"entries",len(row),"groups",len(np.unique(gid)),"sec",round(time.monotonic()-t0,1),flush=True)
np.savez_compressed("E:/DSH-R8-20261224/fit/laplace-v9/region_weights.npz",R=R,U=U,B=B,row=row,gid=gid,w=ww)
