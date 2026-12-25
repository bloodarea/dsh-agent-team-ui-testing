"""Turn the advisor diagnostic red material into pure transparent on the saved
stretch-marked blend (only faces touching stretched edges >1.3 under head turn)."""
import bpy
red=bpy.data.materials["DiagStretchRed"]; nt=red.node_tree
for n in list(nt.nodes):
    if n.type!="OUTPUT_MATERIAL": nt.nodes.remove(n)
outn=next(n for n in nt.nodes if n.type=="OUTPUT_MATERIAL")
tr=nt.nodes.new("ShaderNodeBsdfTransparent"); nt.links.new(tr.outputs[0],outn.inputs["Surface"])
bpy.ops.wm.save_as_mainfile(filepath=bpy.data.filepath,check_existing=False,compress=False)
print("HID_DIAG_RED_SAVED",bpy.data.filepath,flush=True)
