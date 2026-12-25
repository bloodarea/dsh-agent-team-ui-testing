"""Advisor diagnostic for v9 head turn: evaluate rest and 頭 localY=15deg,
rank stretched edges, report endpoints' labels/components/weights/displacement,
and mark faces touching highly stretched edges bright red (no faces deleted)."""
import argparse, sys, math, json, time
from pathlib import Path
import bpy, numpy as np
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser()
ap.add_argument("--labels", required=True); ap.add_argument("--hair-components", default="")
ap.add_argument("--out-json", required=True); ap.add_argument("--out-blend", default="")
ap.add_argument("--deg", type=float, default=15.0); ap.add_argument("--ratio", type=float, default=1.3)
args = ap.parse_args()
obj=bpy.data.objects["R7AnimeMerged"]; me=obj.data; arm=bpy.data.objects["Kanade-Original-Skin-Base_arm"]
nv=len(me.vertices); nf=len(me.polygons)
labels=np.load(args.labels)["labels"]
loops=np.empty(len(me.loops),dtype=np.int32); me.loops.foreach_get("vertex_index",loops); tris=loops.reshape(-1,3)
co0=np.empty(nv*3,dtype=np.float32); me.vertices.foreach_get("co",co0); co0=co0.reshape(-1,3).astype(np.float64)
for pb in arm.pose.bones: pb.rotation_euler=(0,0,0)
head=arm.pose.bones["頭"]; head.rotation_mode="XYZ"; head.rotation_euler=(0,math.radians(args.deg),0); bpy.context.view_layer.update()
hw=arm.matrix_world @ arm.pose.bones["頭"].head; htw=arm.matrix_world @ arm.pose.bones["頭"].tail
print("HEAD_BONE_WORLD", list(hw), list(htw), "axis",list(head.rotation_euler), flush=True)
dg=bpy.context.evaluated_depsgraph_get(); ev=obj.evaluated_get(dg); em=ev.to_mesh()
cp=np.empty(len(em.vertices)*3,dtype=np.float32); em.vertices.foreach_get("co",cp); cp=cp.reshape(-1,3).astype(np.float64); ev.to_mesh_clear()
# class vote
votes=np.zeros((nv,5),dtype=np.int16)
for lab in range(5):
    ids=tris[labels==lab].ravel()
    if len(ids): votes[:,lab]+=np.bincount(ids,minlength=nv).astype(np.int16)
vclass=votes.argmax(axis=1)
# hair connected labels (compact hair vertices -> global ids)
hcomp=np.full(nv,-1,dtype=np.int32)
if args.hair_components and Path(args.hair_components).exists():
    hd=np.load(args.hair_components); hcomp[hd["globalIds"]]=hd["labels"]
e=np.empty(len(me.edges)*2,dtype=np.int32); me.edges.foreach_get("vertices",e); e=e.reshape(-1,2)
rl=np.linalg.norm(co0[e[:,0]]-co0[e[:,1]],axis=1); pl=np.linalg.norm(cp[e[:,0]]-cp[e[:,1]],axis=1)
ratio=np.maximum(pl/np.maximum(rl,1e-9),1.0); delta=pl-rl
order=np.argsort(-ratio)[:200]
names={vg.index:vg.name for vg in obj.vertex_groups}
head_gid=next(i for i,n in names.items() if n=="頭")
def winfo(vi):
    g=sorted([(ge.weight,names.get(ge.group,"?")) for ge in me.vertices[vi].groups],reverse=True)
    return {"v":int(vi),"cls":int(vclass[vi]),"comp":int(hcomp[vi]),"rest":[round(float(x),4) for x in co0[vi]],
            "disp":round(float(np.linalg.norm(cp[vi]-co0[vi])),4),"wsum":round(float(sum(x[0] for x in g)),3),
            "headW":round(float(sum(w for w,n in g if n=="頭")),3),"top":[ [n,round(float(w),3)] for w,n in g[:5]]}
out={"file":bpy.data.filepath,"headBoneHead":list(hw),"headBoneTail":list(htw),"deg":args.deg,"ratioThreshold":args.ratio,
     "edgesTotal":int(len(e)),"edgesRatioGtThreshold":int((ratio>args.ratio).sum()),"top200":[{"ratio":round(float(ratio[i]),3),"restLen":round(float(rl[i]),5),"posedLen":round(float(pl[i]),5),"delta":round(float(delta[i]),4),"a":winfo(int(e[i,0])),"b":winfo(int(e[i,1]))} for i in order]}
Path(args.out_json).write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
# mark faces touching strongly stretched edges bright red
bad=(ratio>args.ratio); badv=np.zeros(nv,dtype=bool); badv[e[bad,0]]=True; badv[e[bad,1]]=True
facebad=badv[tris].any(axis=1); print("STRETCH_FACES_TOUCHING",int(facebad.sum()),flush=True)
if args.out_blend:
    red=bpy.data.materials.get("DiagStretchRed") or bpy.data.materials.new("DiagStretchRed"); red.use_nodes=True
    nt=red.node_tree; [nt.nodes.remove(n) for n in list(nt.nodes) if n.type!="OUTPUT_MATERIAL"]; on=next(n for n in nt.nodes if n.type=="OUTPUT_MATERIAL"); emn=nt.nodes.new("ShaderNodeEmission"); emn.inputs["Color"].default_value=(0.9,0.03,0.02,1); emn.inputs["Strength"].default_value=1.2; nt.links.new(emn.outputs[0],on.inputs["Surface"])
    while len(me.materials)<3: me.materials.append(None)
    me.materials[2]=red
    mi=np.empty(nf,dtype=np.int32); me.polygons.foreach_get("material_index",mi); mi[facebad]=2; me.polygons.foreach_set("material_index",mi); me.update()
    head.rotation_euler=(0,0,0); bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=args.out_blend,check_existing=False,compress=False)
print("DIAG_DONE",args.out_json,flush=True)
