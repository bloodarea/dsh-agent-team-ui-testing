"""R7-01 anime: classify remaining welded boundary / non-manifold edges of merged.blend."""
import json
import sys

import bmesh
import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
blend = argv[0]
bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
me = [o for o in bpy.data.objects if o.type == "MESH"][0].data
bm = bmesh.new()
bm.from_mesh(me)
bm.verts.ensure_lookup_table()
bm.edges.ensure_lookup_table()
bm.faces.ensure_lookup_table()

inc = {}
for e in bm.edges:
    inc.setdefault(len(e.link_faces), []).append(e)
print("EDGE_INCIDENCE", {k: len(v) for k, v in sorted(inc.items())})

for k in sorted(inc):
    if k == 2:
        continue
    es = inc[k]
    print("== incidence", k, "count", len(es))
    for e in es[:10]:
        fs = list(e.link_faces)
        ar = [round(f.calc_area(), 10) for f in fs]
        print("  edge z", round(sum(v.co.z for v in e.verts) / 2, 4),
              "len", round(e.calc_length(), 5), "faces", len(fs), "areas", ar)

# boundary loop detail
bes = inc.get(1, [])
if bes:
    print("BOUNDARY loop edges:")
    for e in bes:
        for v in e.verts:
            print("   v", tuple(round(c, 5) for c in v.co), "linkfaces", len(v.link_faces),
                  "linkedges", len(v.link_edges))
        break
    # walk the loop
    adj = {}
    for e in bes:
        for v in e.verts:
            adj.setdefault(v, []).append(e)
    start = bes[0].verts[0]
    loop = [start]
    cur = start
    seen = {start}
    while True:
        nxt = None
        for e in adj.get(cur, []):
            o = e.other_vert(cur)
            if o not in seen:
                nxt = o
                break
        if nxt is None:
            break
        seen.add(nxt)
        loop.append(nxt)
        cur = nxt
    print("  loop verts", len(loop), [(round(v.co.x, 4), round(v.co.y, 4), round(v.co.z, 4)) for v in loop])
    # does the loop have repeated vertices (slit)?
    print("  distinct", len(set(v.index for v in loop)))
sys.stdout.flush()
