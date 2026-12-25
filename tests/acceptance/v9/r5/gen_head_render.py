import bpy, bmesh, math, json
from mathutils import Vector
from pathlib import Path
OUT = Path(r"F:/SourceCodeLibrary/Projects/dsh-agent-team-ui-testing/tests/acceptance/runs/v9-r5-r2head-gen-v1")
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(OUT/"generated_head.glb"))
o=[x for x in bpy.context.scene.objects if x.type=="MESH"][0]
me=o.data
g=bpy.data.materials.new("GenGray"); g.use_nodes=True
b=next(n for n in g.node_tree.nodes if n.type=="BSDF_PRINCIPLED")
b.inputs["Base Color"].default_value=(0.58,0.57,0.55,1); b.inputs["Roughness"].default_value=0.6
me.materials.clear(); me.materials.append(g)
for p in me.polygons: p.use_smooth=True
bb=[o.matrix_world @ Vector(c) for c in o.bound_box]
lo=Vector((min(p.x for p in bb),min(p.y for p in bb),min(p.z for p in bb)))
hi=Vector((max(p.x for p in bb),max(p.y for p in bb),max(p.z for p in bb)))
c=(lo+hi)/2; H=hi.z-lo.z
sc=bpy.context.scene
sc.render.engine='BLENDER_EEVEE'; sc.render.resolution_x=720; sc.render.resolution_y=720
sc.render.image_settings.file_format='PNG'; sc.render.film_transparent=True
sc.view_settings.view_transform='AgX'
if sc.world is None: sc.world=bpy.data.worlds.new("W")
sc.world.use_nodes=True
sc.world.node_tree.nodes['Background'].inputs[0].default_value=(0.05,0.05,0.06,1)
k=H/1.68
for role,pos,e in [("Key",(-2.5*k,-4*k,3.4*k),420*k*k),("Fill",(2.6*k,-3.5*k,2.4*k),220*k*k),("Rim",(.5*k,2.7*k,3.4*k),300*k*k)]:
    ld=bpy.data.lights.new(role,'AREA'); ld.energy=e; ld.size=2.0*k
    lo_=bpy.data.objects.new(role,ld); sc.collection.objects.link(lo_); lo_.location=(c.x+pos[0],c.y+pos[1],c.z+pos[2])
    d=Vector((c.x-l_.location.x, c.y-l_.location.y, c.z-l_.location.z)) if False else None
    lo_.rotation_euler=(Vector((c.x,c.y,c.z))-lo_.location).to_track_quat('-Z','Y').to_euler()
cd=bpy.data.cameras.new("Cam"); cam=bpy.data.objects.new("Cam",cd); sc.collection.objects.link(cam); sc.camera=cam; cd.type='ORTHO'
def shoot(name, center, scale, az):
    r=math.radians(az)
    cam.location=(center[0]+5*math.sin(r), center[1]-5*math.cos(r), center[2])
    cam.rotation_euler=(Vector(center)-cam.location).to_track_quat('-Z','Y').to_euler()
    cd.ortho_scale=scale; sc.render.filepath=str(OUT/name); bpy.ops.render.render(write_still=True)
for nm,az in [("front",0),("left45",-45),("right45",45),("left90",-90),("right90",90),("back",180)]:
    shoot(f"gen_{nm}.png", (c.x,c.y,c.z), max(H,hi.x-lo.x)*1.05, az)
fc=(c.x,c.y,hi.z-H*0.12)
shoot("gen_face_closeup.png", fc, H*0.32, 0)
st={"verts":len(me.vertices),"faces":len(me.polygons),"bbox":[[round(x,3) for x in lo],[round(x,3) for x in hi]]}
(OUT/"gen-head-stats.json").write_text(json.dumps(st,indent=2),encoding="utf-8")
print("GEN_RENDER_OK", json.dumps(st))
