"""Locate the fan-cap hubs inside merged.blend (the O-01 chest destruction)."""
import sys

import bmesh
import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=argv[0], load_ui=False, use_scripts=False)
me = [o for o in bpy.data.objects if o.type == "MESH"][0].data
bm = bmesh.new()
bm.from_mesh(me)
bm.verts.ensure_lookup_table()
bm.faces.ensure_lookup_table()
hubs = [v for v in bm.verts if len(v.link_edges) > 64]
print("HUBS", len(hubs))
for v in sorted(hubs, key=lambda x: -len(x.link_edges))[:20]:
    fs = list(v.link_faces)
    mats = {}
    for f in fs:
        mats[f.material_index] = mats.get(f.material_index, 0) + 1
    area = sum(f.calc_area() for f in fs)
    zs = [w.co.z for w in v.link_edges for w in [w.other_vert(v)]]
    print("  v%d deg=%d faces=%d pos=(%.4f,%.4f,%.4f) area=%.2e mats=%s nbrZ=[%.4f,%.4f]"
          % (v.index, len(v.link_edges), len(fs), v.co.x, v.co.y, v.co.z, area, mats,
             min(zs), max(zs)))
sys.stdout.flush()
