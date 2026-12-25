"""Print the in/out classification of the first incidence-4 edge to debug the vertex split."""
import sys

import bmesh
import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=argv[0], load_ui=False, use_scripts=False)
me = [o for o in bpy.data.objects if o.type == "MESH"][0].data
bm = bmesh.new()
bm.from_mesh(me)
bm.verts.ensure_lookup_table()
bm.edges.ensure_lookup_table()
bm.faces.ensure_lookup_table()

nm = [e for e in bm.edges if len(e.link_faces) > 2]
seen_v = set()
for e in nm[:6]:
    u, v = e.verts
    hub, vv = (u, v) if len(u.link_edges) >= len(v.link_edges) else (v, u)
    print("NM edge: hub", hub.index, "deg", len(hub.link_edges), "vv", vv.index,
          "deg", len(vv.link_edges), "inc", len(e.link_faces))
    for f in e.link_faces:
        ordered = [l.vert for l in f.loops]
        ring = None
        for i in range(3):
            a, b = ordered[i], ordered[(i + 1) % 3]
            if a is not hub and b is not hub:
                ring = (a.index, b.index)
        print("   face", f.index, "loops", [x.index for x in ordered], "ring", ring,
              "ring_has_vv", vv.index in ring if ring else None)
    print("   vv link faces:", [(f.index, len(f.verts)) for f in vv.link_faces])
    print("   vv link edges:", [(ed.index, ed.other_vert(vv).index, len(ed.link_faces)) for ed in vv.link_edges])
sys.stdout.flush()
