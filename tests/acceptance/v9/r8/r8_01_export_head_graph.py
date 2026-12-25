"""Export v9 full mesh rest coords, edges and head-turn stretch seed vertices."""
import argparse, sys, math, time
from pathlib import Path
import bpy, numpy as np
if "--" in sys.argv:
    i=sys.argv.index("--"); sys.argv=[sys.argv[0]]+sys.argv[i+1:]
ap=argparse.ArgumentParser(); ap.add_argument("--out",required=True); ap.add_argument("--ratio",type=float,default=1.3); args=ap.parse_args()
obj=bpy.data.objects["R7AnimeMerged"]; me=obj.data; arm=bpy.data.objects["Kanade-Original-Skin-Base_arm"]; nv=len(me.vertices)
co=np.empty(nv*3,dtype=np.float32); me.vertices.foreach_get("co",co); co=co.reshape(-1,3)
e=np.empty(len(me.edges)*2,dtype=np.int32); me.edges.foreach_get("vertices",e); e=e.reshape(-1,2)
for pb in arm.pose.bones: pb.rotation_euler=(0,0,0)
pb=arm.pose.bones["頭"]; pb.rotation_mode="XYZ"; pb.rotation_euler=(0,math.radians(15),0); bpy.context.view_layer.update()
dg=bpy.context.evaluated_depsgraph_get(); ev=obj.evaluated_get(dg); em=ev.to_mesh(); cp=np.empty(nv*3,dtype=np.float32); em.vertices.foreach_get("co",cp); cp=cp.reshape(-1,3); ev.to_mesh_clear()
rl=np.linalg.norm(co[e[:,0]]-co[e[:,1]],axis=1); pl=np.linalg.norm(cp[e[:,0]]-cp[e[:,1]],axis=1)
bad=(pl>args.ratio*rl+1e-5)&(rl>1e-9)
seeds=np.unique(e[bad]); print("GRAPH_EXPORT",nv,len(e),"stretchedEdges",int(bad.sum()),"seedVerts",len(seeds),flush=True)
np.savez(args.out,coords=co,edges=e,seeds=seeds,badEdges=np.where(bad)[0].astype(np.int32))
pb.rotation_euler=(0,0,0); bpy.context.view_layer.update()
