import bpy, bmesh, math
import numpy as np
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=r"F:/SourceCodeLibrary/Projects/dsh-agent-team-ui-testing/tests/acceptance/runs/v9-r5-r2head-gen-v1/generated_head.glb")
o=[x for x in bpy.context.scene.objects if x.type=="MESH"][0]
bm=bmesh.new(); bm.from_mesh(o.data); bm.faces.ensure_lookup_table()
seen=set(); comps=[]
for f in bm.faces:
    if f.index in seen: continue
    st=[f]; comp=[f]; seen.add(f.index)
    while st:
        c=st.pop()
        for e in c.edges:
            for nf in e.link_faces:
                if nf.index not in seen:
                    seen.add(nf.index); st.append(nf); comp.append(nf)
    comps.append(comp)
comps.sort(key=len, reverse=True)
print("NCOMP", len(comps))
for i,c in enumerate(comps[:8]):
    xs=[v.co.x for f in c for v in f.verts]; ys=[v.co.y for f in c for v in f.verts]; zs=[v.co.z for f in c for v in f.verts]
    print("COMP", i, len(c), "x", round(min(xs),3), round(max(xs),3), "y", round(min(ys),3), round(max(ys),3), "z", round(min(zs),3), round(max(zs),3))
