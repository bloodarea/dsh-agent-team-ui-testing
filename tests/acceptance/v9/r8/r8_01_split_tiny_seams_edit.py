"""Actually split the sub-mm fused hair/collar seams (advisor-recommended):
object-mode select only edges with rest length <0.8mm and opposite head weight,
enter Edit Mode and bpy.ops.mesh.edge_split(type='EDGE'). Duplicated vertices
retain their original weights; the two materials/cloth-hair sides can move apart."""
import argparse, sys, time
from pathlib import Path
import bpy, numpy as np
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("--max-rest", type=float, default=0.0008); args = ap.parse_args()
obj=bpy.data.objects["R7AnimeMerged"]; me=obj.data
for o in bpy.context.view_layer.objects: o.select_set(False)
obj.hide_set(False); obj.hide_viewport=False; obj.select_set(True); bpy.context.view_layer.objects.active=obj
if obj.mode!="OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
nv=len(me.vertices); names={vg.index:vg.name for vg in obj.vertex_groups}; head_gid=next(i for i,n in names.items() if n=="頭")
hw=np.zeros(nv,dtype=np.float32)
for v in me.vertices:
    for ge in v.groups:
        if ge.group==head_gid: hw[v.index]=ge.weight; break
co=np.empty(nv*3,dtype=np.float32); me.vertices.foreach_get("co",co); co=co.reshape(-1,3).astype(np.float32)
e=np.empty(len(me.edges)*2,dtype=np.int32); me.edges.foreach_get("vertices",e); e=e.reshape(-1,2)
t0=time.monotonic(); rl=np.linalg.norm(co[e[:,0]]-co[e[:,1]],axis=1)
bad=(rl<args.max_rest)&(np.abs(hw[e[:,0]]-hw[e[:,1]])>0.5)
print("TO_SPLIT_EDGES",int(bad.sum()),"of",len(e),"sec",round(time.monotonic()-t0,1),flush=True)
# deselect all then select only target edges in object mode
me.vertices.foreach_set("select",np.zeros(nv,dtype=np.bool_)); me.edges.foreach_set("select",np.zeros(len(e),dtype=np.bool_)); me.polygons.foreach_set("select",np.zeros(len(me.polygons),dtype=np.bool_))
me.edges.foreach_set("select",bad.astype(np.bool_)); me.update()
bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_mode(type="EDGE"); t1=time.monotonic()
bpy.ops.mesh.edge_split(type="EDGE"); print("EDGE_SPLIT_DONE",round(time.monotonic()-t1,1),flush=True)
bpy.ops.object.mode_set(mode="OBJECT")
print("AFTER_SPLIT verts",len(me.vertices),"edges",len(me.edges),"faces",len(me.polygons),flush=True)
bpy.ops.wm.save_as_mainfile(filepath=args.out,check_existing=False,compress=False)
print("TINY_SEAM_SPLIT_SAVED",args.out,flush=True)
