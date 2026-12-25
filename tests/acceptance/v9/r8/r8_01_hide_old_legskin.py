"""On v18 (garments kept on pelvis), hide old R7 SKIN faces below the skirt
waistline (z<0.06) so moving leg skin no longer pokes through the static
long skirt when a leg lifts. Body/shoes/other skin untouched."""
import argparse, sys
from pathlib import Path
import bpy, numpy as np
if "--" in sys.argv:
    i=sys.argv.index("--"); sys.argv=[sys.argv[0]]+sys.argv[i+1:]
ap=argparse.ArgumentParser(); ap.add_argument("--labels",required=True); ap.add_argument("--out",required=True); args=ap.parse_args()
obj=bpy.data.objects["R7AnimeMerged"]; me=obj.data; nv=len(me.vertices); nf=len(me.polygons)
labels=np.load(args.labels)["labels"]
loops=np.empty(len(me.loops),dtype=np.int32); me.loops.foreach_get("vertex_index",loops); tris=loops.reshape(-1,3)
co=np.empty(nv*3,dtype=np.float32); me.vertices.foreach_get("co",co); co=co.reshape(-1,3)
votes=np.zeros((nv,5),dtype=np.int16)
for lab in range(5):
    ids=tris[labels==lab].ravel()
    if len(ids): votes[:,lab]+=np.bincount(ids,minlength=nv).astype(np.int16)
vclass=votes.argmax(axis=1)
cent=co[tris].mean(axis=1)
face_vote=np.zeros((nf,5),dtype=np.int8)
for lab in range(5): face_vote[:,lab]=votes[tris,lab].sum(axis=1)
face_cls=face_vote.argmax(axis=1)
# old skin below waist (legs/feet), leave boots label3 and all garments untouched
hide=(face_cls==0)&(cent[:,2]<0.06)
mi=np.empty(nf,dtype=np.int32); me.polygons.foreach_get("material_index",mi); before=int((mi==1).sum()); hidden=hide&(mi!=1); mi[hidden]=1; me.polygons.foreach_set("material_index",mi); me.update()
print("OLD_LEGSKIN_HIDDEN faces",int(hidden.sum()),"beforeHidden",before,"mat0",int((mi==0).sum()),"mat1",int((mi==1).sum()),flush=True)
bpy.ops.wm.save_as_mainfile(filepath=args.out,check_existing=False,compress=False); print("OLD_LEGSKIN_SAVED",args.out,flush=True)
