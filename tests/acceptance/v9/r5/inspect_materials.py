import bpy, sys, json
p = sys.argv[sys.argv.index("--")+1]
bpy.ops.wm.open_mainfile(filepath=p)
out = []
for m in bpy.data.materials:
    if not m.use_nodes: 
        out.append({"name": m.name, "nodes": False}); continue
    bsdf = None
    for n in m.node_tree.nodes:
        if n.type == "BSDF_PRINCIPLED": bsdf = n; break
    if bsdf is None:
        out.append({"name": m.name, "bsdf": None, "types": [n.type for n in m.node_tree.nodes]})
        continue
    bc = bsdf.inputs["Base Color"].default_value[:3]
    out.append({"name": m.name, "baseColor": [round(c,3) for c in bc],
                "roughness": round(float(bsdf.inputs["Roughness"].default_value),3),
                "metallic": round(float(bsdf.inputs["Metallic"].default_value),3),
                "ior": round(float(bsdf.inputs["IOR"].default_value),3) if "IOR" in bsdf.inputs else None,
                "alpha": round(float(bsdf.inputs["Alpha"].default_value),3) if "Alpha" in bsdf.inputs else None})
print("MATS|" + json.dumps(out, ensure_ascii=False))
print("OBJCOUNT|" + str(sum(1 for o in bpy.context.scene.objects if o.type == "MESH")))
