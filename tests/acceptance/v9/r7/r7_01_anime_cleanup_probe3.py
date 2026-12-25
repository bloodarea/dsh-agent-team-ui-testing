"""Inspect the hub vertex structure causing incidence-4 edges."""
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

nm_edges = [e for e in bm.edges if len(e.link_faces) > 2]
from collections import Counter
cnt = Counter()
for e in nm_edges:
    for v in e.verts:
        cnt[v.index] += 1
print("hub candidates:", cnt.most_common(12))
hub = bm.verts[cnt.most_common(1)[0][0]]
print("HUB", hub.index, tuple(round(c, 4) for c in hub.co), "deg", len(hub.link_edges),
      "faces", len(hub.link_faces))
for f in hub.link_faces:
    print("  face", f.index, "area", round(f.calc_area(), 9),
          "verts", [(v.index, round(v.co.z, 4)) for v in f.verts])
print("hub link edges incidence:")
for e in hub.link_edges:
    print("  e", e.index, "other", e.other_vert(hub).index, "inc", len(e.link_faces),
          "area", round(e.calc_area(), 8) if hasattr(e, 'calc_area') else "")
# also check: are there two vertices very close to the hub (coincident fans)?
import numpy as np
co = np.array([v.co[:] for v in bm.verts])
d = np.linalg.norm(co - co[hub.index], axis=1)
near = np.argsort(d)[:8]
print("nearest verts to hub:", [(int(i), round(float(d[i]), 6), tuple(round(float(x), 4) for x in co[i])) for i in near])
sys.stdout.flush()
