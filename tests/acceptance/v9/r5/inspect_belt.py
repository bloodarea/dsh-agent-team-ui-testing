import bpy, sys
from mathutils import Vector
p = sys.argv[sys.argv.index("--")+1]
bpy.ops.wm.open_mainfile(filepath=p)
for o in bpy.context.scene.objects:
    if o.type == "MESH" and ("Belt" in o.name or "Button" in o.name):
        bb = [o.matrix_world @ Vector(c) for c in o.bound_box]
        print("OBJ", o.name, "mats", [m.name for m in o.data.materials][:2],
              "bbox", [round(min(v[i] for v in bb),3) for i in range(3)], [round(max(v[i] for v in bb),3) for i in range(3)])
