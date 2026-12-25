"""R7-01-ANIME-FIX: locate the residual boundary / non-manifold edges of the rebuilt merge."""
import json
import os
import sys

import bmesh
import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
blend, out_json = argv[0], argv[1]
bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
obj = [o for o in bpy.data.objects if o.type == "MESH"][0]
bm = bmesh.new()
bm.from_mesh(obj.data)
bm.verts.ensure_lookup_table()
bm.edges.ensure_lookup_table()
bm.faces.ensure_lookup_table()

def pt(v):
    return [round(float(c), 6) for c in v.co]

res = {"blend": blend, "verts": len(bm.verts), "edges": len(bm.edges), "faces": len(bm.faces)}
bnd = [e for e in bm.edges if len(e.link_faces) == 1]
nm = [e for e in bm.edges if len(e.link_faces) > 2]
res["boundaryEdges"] = len(bnd)
res["nonManifoldEdges"] = len(nm)
res["boundary"] = [{"len": round(e.calc_length(), 8),
                    "v0": pt(e.verts[0]), "v1": pt(e.verts[1]),
                    "faceArea": round(e.link_faces[0].calc_area(), 10) if e.link_faces else None}
                   for e in bnd[:40]]
res["nonManifold"] = [{"incidence": len(e.link_faces), "len": round(e.calc_length(), 8),
                       "v0": pt(e.verts[0]), "v1": pt(e.verts[1]),
                       "areas": [round(f.calc_area(), 10) for f in e.link_faces]}
                      for e in nm[:40]]

# small boundary loops
bedges = {e for e in bnd}
adj = {}
for e in bnd:
    for v in e.verts:
        adj.setdefault(v, []).append(e)
seen = set()
loops = []
for e0 in bnd:
    if e0 in seen:
        continue
    comp = []
    stack = [e0]
    seen.add(e0)
    while stack:
        e = stack.pop()
        comp.append(e)
        for v in e.verts:
            for e2 in adj.get(v, []):
                if e2 not in seen:
                    seen.add(e2)
                    stack.append(e2)
    vs = set()
    for e in comp:
        vs.update(e.verts)
    c = [sum(v.co[i] for v in vs) / len(vs) for i in range(3)]
    spread = max((v.co - vs.__iter__().__next__().co).length for v in vs) if len(vs) > 1 else 0.0
    loops.append({"edges": len(comp), "verts": len(vs),
                  "centroid": [round(float(x), 6) for x in c],
                  "spreadFromFirst": round(float(spread), 6)})
res["boundaryClusters"] = loops

# clusters of near-coincident vertices around each non-manifold edge
res["nmVertNeighbourhood"] = []
for e in nm[:10]:
    vs = set()
    for v in e.verts:
        vs.add(v)
        for f in v.link_faces:
            vs.update(f.verts)
    res["nmVertNeighbourhood"].append({
        "verts": len(vs), "edgeLen": round(e.calc_length(), 8),
        "coords": [pt(v) for v in list(vs)[:12]]})

open(out_json, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=1))
print("NECKSCAN_OK", out_json)
sys.stdout.flush()
os._exit(0)
