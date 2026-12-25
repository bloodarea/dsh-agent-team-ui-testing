import bpy, sys, numpy as np
glb = sys.argv[sys.argv.index("--")+1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
o=[x for x in bpy.context.scene.objects if x.type=="MESH"][0]
m=o.data.materials[0]; nt=m.node_tree
bs=[n for n in nt.nodes if n.type=="BSDF_PRINCIPLED"][0]
tex=[n for n in nt.nodes if n.type=="TEX_IMAGE" and n.image is not None][0]
nt.links.new(tex.outputs["Color"], bs.inputs["Base Color"])
sc=bpy.context.scene; sc.render.engine="CYCLES"; sc.cycles.samples=2; sc.cycles.device="CPU"
img=bpy.data.images.new("BK", width=128, height=128, alpha=False)
node=nt.nodes.new("ShaderNodeTexImage"); node.image=img; nt.nodes.active=node
bpy.ops.object.select_all(action="DESELECT"); o.select_set(True); bpy.context.view_layer.objects.active=o
for attrs in [("opaque-nobackface",)]:
    try:
        m.blend_method="OPAQUE"
    except Exception as e: print("bm err", e)
    m.use_backface_culling=False
bpy.ops.object.bake(type="DIFFUSE", pass_filter={"COLOR"}, margin=0, use_clear=True)
a=np.array(img.pixels[:],dtype=np.float32).reshape(128,128,4)
print("RES_OPAQUE", a.reshape(-1,4).max(axis=0), a.reshape(-1,4).mean(axis=0))
# also inspect all principled inputs
for i in bs.inputs:
    print("IN", i.name, i.is_linked, (jsonable(i.default_value) if not i.is_linked else "linked"))
def jsonable(v): pass
