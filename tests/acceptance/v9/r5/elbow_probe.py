import bpy, sys, json
from pathlib import Path
from mathutils import Vector
from mathutils.bvhtree import BVHTree
blend = Path(sys.argv[sys.argv.index("--")+1])
bpy.ops.wm.open_mainfile(filepath=str(blend.resolve()))
dg = bpy.context.evaluated_depsgraph_get()
def mv(o):
    ev=o.evaluated_get(dg); me=ev.to_mesh(); mw=ev.matrix_world
    v=[mw@x.co for x in me.vertices]; f=[tuple(p.vertices) for p in me.polygons]; ev.to_mesh_clear(); return v,f
allv, allf = [], []
for o in bpy.context.scene.objects:
    if o.type=="MESH" and o.name.startswith("Cloth."):
        v,f = mv(o); off=len(allv); allv+=v; allf+=[tuple(i+off for i in face) for face in f]
bt=BVHTree.FromPolygons(allv,allf)
body=bpy.data.objects["Body"]
bv=[body.matrix_world@x.co for x in body.data.vertices]
d=[bt.find_nearest(v)[3] for v in bv]
el=[Vector((0.291,0,1.109)), Vector((-0.291,0,1.109))]
def near(p): return min((p-q).length for q in el) < 0.05
reg=[i for i,p in enumerate(bv) if near(p)]
print("ELBOW_REGION", len(reg), "dist hist", {t: sum(1 for i in reg if d[i] <= t) for t in (0.01,0.015,0.02,0.025,0.03,0.05)})
print("ALL", {t: sum(1 for x in d if x <= t) for t in (0.01,0.015,0.02,0.025,0.03)})
