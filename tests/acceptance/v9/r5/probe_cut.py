import bpy, bmesh
from mathutils import Vector
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=r"F:/SourceCodeLibrary/Projects/dsh-agent-team-ui-testing/tests/acceptance/evidence/v9/heads/r2/realistic-generate/white.glb")
o=[x for x in bpy.context.scene.objects if x.type=="MESH"][0]
print("matrix", [round(v,3) for row in o.matrix_world for v in row])
zs=[v.co.z for v in o.data.vertices]
print("local z", min(zs), max(zs), "polys", len(o.data.polygons))
bm=bmesh.new(); bm.from_mesh(o.data); bm.faces.ensure_lookup_table()
kill=[f for f in bm.faces if f.calc_center_median().z < 0.29]
print("kill", len(kill), "of", len(bm.faces))
bmesh.ops.delete(bm, geom=kill, context='FACES')
print("after", len(bm.faces))
bm.to_mesh(o.data); bm.free(); o.data.update()
print("polys after", len(o.data.polygons), "min z", min(v.co.z for v in o.data.vertices))
