import bpy, sys, collections
p = sys.argv[sys.argv.index("--")+1]
bpy.ops.wm.open_mainfile(filepath=p)
c = collections.Counter(o.type for o in bpy.context.scene.objects)
print("TYPES|" + str(dict(c)))
print("LIGHTS|" + str([(o.name, o.data.type, round(o.data.energy,1), [round(x,2) for x in o.data.color]) for o in bpy.context.scene.objects if o.type=="LIGHT"]))
print("CAMS|" + str([o.name for o in bpy.context.scene.objects if o.type=="CAMERA"]))
print("ENGINE|" + str(bpy.context.scene.render.engine), bpy.context.scene.render.resolution_x, bpy.context.scene.render.resolution_y)
print("VT|" + str(bpy.context.scene.view_settings.view_transform), bpy.context.scene.view_settings.look)
