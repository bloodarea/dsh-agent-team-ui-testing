import bpy, bmesh
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=r"F:/SourceCodeLibrary/Projects/dsh-agent-team-ui-testing/tests/acceptance/evidence/v9/heads/r2/realistic-generate/white.glb")
o=[x for x in bpy.context.scene.objects if x.type=="MESH"][0]
bm=bmesh.new(); bm.from_mesh(o.data); bm.faces.ensure_lookup_table()
seen=set(); out=[]
for f in bm.faces:
    if f.index in seen: continue
    st=[f]; comp=[f]; seen.add(f.index)
    while st:
        c=st.pop()
        for e in c.edges:
            for nf in e.link_faces:
                if nf.index not in seen: seen.add(nf.index); st.append(nf); comp.append(nf)
    zs=[v.co.z for fc in comp for v in fc.verts]; xs=[v.co.x for fc in comp for v in fc.verts]
    out.append((len(comp), round(min(zs),3), round(max(zs),3), round(max(xs)-min(xs),3)))
out.sort(reverse=True)
for i, row in enumerate(out[:15]): print("COMP", i, row)
print("NCOMP", len(out))
