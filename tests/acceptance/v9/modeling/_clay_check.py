import bpy, sys, math
from mathutils import Vector
p=r'F:\SourceCodeLibrary\Projects\dsh-agent-team-ui-testing\tests\acceptance\runs\v9-r2-realistic-head-v9\candidate.blend'
bpy.ops.wm.open_mainfile(filepath=p)
obj=[o for o in bpy.context.scene.objects if o.type=='MESH'][0]
m=bpy.data.materials.new('Clay'); m.use_nodes=True
n=m.node_tree.nodes; l=m.node_tree.links
b=next(x for x in n if x.type=='BSDF_PRINCIPLED')
b.inputs['Base Color'].default_value=(0.7,0.68,0.65,1); b.inputs['Roughness'].default_value=0.7
obj.data.materials.clear(); obj.data.materials.append(m)
for poly in obj.data.polygons: poly.material_index=0
out=r'F:\SourceCodeLibrary\Projects\dsh-agent-team-ui-testing\tests\acceptance\runs\v9-r2-realistic-head-v9'
cam=bpy.context.scene.camera; scene=bpy.context.scene
bbox=[obj.matrix_world @ Vector(c) for c in obj.bound_box]
cx=(min(v.x for v in bbox)+max(v.x for v in bbox))/2; cy=(min(v.y for v in bbox)+max(v.y for v in bbox))/2; cz=(min(v.z for v in bbox)+max(v.z for v in bbox))/2
h=max(v.z for v in bbox)-min(v.z for v in bbox)
for name,loc,at,ortho in [('clay45',(cx+5*math.sin(math.radians(45)),cy-5*math.cos(math.radians(45)),cz),(cx,cy,cz),h*1.12),('clayside',(cx+5,cy,cz),(cx,cy,cz),h*1.12)]:
    cam.location=loc; cam.rotation_euler=(Vector(at)-cam.location).to_track_quat('-Z','Y').to_euler(); cam.data.type='ORTHO'; cam.data.ortho_scale=ortho
    scene.render.filepath=out+'\\'+name+'.png'
    bpy.ops.render.render(write_still=True)
print('clay done', out)
