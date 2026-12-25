import bpy, sys
from mathutils import Vector
bpy.ops.wm.open_mainfile(filepath=sys.argv[sys.argv.index("--")+1])
dg=bpy.context.evaluated_depsgraph_get()
for px,py in [(508,446),(500,430),(520,460),(480,420)]:
    xw=(px-360)/(1080/1.848); zw=0.84+(540-py)/(1080/1.848)
    o=Vector((xw,-5,zw)); d=Vector((0,1,0))
    hit=bpy.context.scene.ray_cast(dg,o,d)
    print("HIT", px,py, round(xw,3), round(zw,3), hit[0], hit[4].name if hit[4] else None)
