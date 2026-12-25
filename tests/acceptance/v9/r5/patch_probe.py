import bpy, sys
from mathutils import Vector
from mathutils.bvhtree import BVHTree
bpy.ops.wm.open_mainfile(filepath=sys.argv[sys.argv.index("--")+1])
dg=bpy.context.evaluated_depsgraph_get()
def mv(o):
    ev=o.evaluated_get(dg); me=ev.to_mesh(); mw=ev.matrix_world
    v=[mw@x.co for x in me.vertices]; f=[tuple(p.vertices) for p in me.polygons]; ev.to_mesh_clear(); return v,f
allv,allf=[],[]
for o in bpy.context.scene.objects:
    if o.type=="MESH" and o.name.startswith("Cloth."):
        v,f=mv(o); off=len(allv); allv+=v; allf+=[tuple(i+off for i in fc) for fc in f]
bt=BVHTree.FromPolygons(allv,allf)
body=bpy.data.objects["Body"]; bv=[body.matrix_world@v.co for v in body.data.vertices]
sel=[v for v in bv if 0.22<=v.x<=0.30 and 0.95<=v.z<=1.05]
ds=sorted(bt.find_nearest(v)[3] for v in sel)
print("patch verts", len(sel), "min", round(ds[0],4), "median", round(ds[len(ds)//2],4), "max", round(ds[-1],4))
for t in (0.005,0.01,0.015,0.02,0.03,0.04,0.05): print(t, sum(1 for d in ds if d<=t))
