import bpy, sys
bpy.ops.wm.open_mainfile(filepath=sys.argv[sys.argv.index("--")+1])
b=bpy.data.objects["Body"]
a=b["kit.anchors"]
for k in ("ankle.L","toe.L","knee.L","ankle.R","toe.R"):
    print("ANC", k, [round(x,3) for x in a[k]])
