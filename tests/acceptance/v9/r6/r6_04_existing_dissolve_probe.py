import bpy, sys, json
blend = r"F:\SourceCodeLibrary\Projects\dsh-agent-team-ui-testing\tests\acceptance\evidence\v9\r6\r6-04\existing_body_c2\realistic_body_existing_c2.blend"
bpy.ops.wm.open_mainfile(filepath=blend)
obj = [o for o in bpy.data.objects if o.type == 'MESH'][0]
me = obj.data
zf_before = [p.index for p in me.polygons if p.area <= 1e-12]
print("ZERO_BEFORE", len(zf_before))
bpy.context.view_layer.objects.active = obj
obj.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='DESELECT')
bpy.ops.object.mode_set(mode='OBJECT')
for fi in zf_before:
    me.polygons[fi].select = True
bpy.ops.object.mode_set(mode='EDIT')
try:
    bpy.ops.mesh.select_mode(type='FACE')
    res = list(bpy.ops.mesh.dissolve_degenerate(threshold=1e-9))
except Exception as e:
    print("ERR", type(e).__name__, e); res = None
bpy.ops.object.mode_set(mode='OBJECT')
zf_after = [p.index for p in me.polygons if p.area <= 1e-12]
print("ZERO_AFTER", len(zf_after), "RES", res)
print("COUNTS", len(me.vertices), len(me.polygons))
sys.stdout.flush()
import os; os._exit(0)
