"""Try several cleanup strategies on merged.blend in-memory; report readbacks, do not save."""
import sys

import bmesh
import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
blend = argv[0]
bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
me = [o for o in bpy.data.objects if o.type == "MESH"][0].data


def stats(bm):
    inc = {}
    for e in bm.edges:
        inc[len(e.link_faces)] = inc.get(len(e.link_faces), 0) + 1
    return {"boundary": inc.get(1, 0), "nm": sum(v for k, v in inc.items() if k > 2),
            "inc": dict(sorted(inc.items()))}


def fresh():
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    return bm


def bad_faces(bm):
    bs = [e for e in bm.edges if len(e.link_faces) != 2]
    fs = set()
    for e in bs:
        fs.update(e.link_faces)
    return bs, fs


bm = fresh()
print("S0", stats(bm), "badfaces", len(bad_faces(bm)[1]))
bs, fs = bad_faces(bm)
from collections import Counter
print("bad face areas", Counter(round(f.calc_area(), 8) for f in fs).most_common(5))

# --- experiment 1: fill boundary edges with triangle_fill ---
bm = fresh()
bes = [e for e in bm.edges if len(e.link_faces) == 1]
try:
    r = bmesh.ops.triangle_fill(bm, use_beauty=True, use_dissolve=False, edges=bes)
    print("E1 triangle_fill ->", stats(bm), "newfaces", len(r.get("geom", [])))
except Exception as ex:
    print("E1 exception", ex)

# --- experiment 2: holes_fill on boundary edges ---
bm = fresh()
bes = [e for e in bm.edges if len(e.link_faces) == 1]
try:
    r = bmesh.ops.holes_fill(bm, edges=bes, sides=0)
    print("E2 holes_fill ->", stats(bm), "newfaces", len(r.get("faces", [])))
except Exception as ex:
    print("E2 exception", ex)

# --- experiment 3: dissolve degenerate then fill ---
bm = fresh()
try:
    r = bmesh.ops.dissolve_degenerate(bm, dist=1e-6, edges=list(bm.edges))
    print("E3 dissolve_degenerate ->", stats(bm), "geom", len(r.get("geom", [])))
except Exception as ex:
    print("E3 exception", ex)

# --- experiment 4: delete bad faces (all faces adjacent to non-2 edges), then fill loops ---
bm = fresh()
bs, fs = bad_faces(bm)
print("E4 will delete", len(fs), "faces")
bmesh.ops.delete(bm, geom=list(fs), context="FACES")
print("E4 after delete", stats(bm))
bes2 = [e for e in bm.edges if len(e.link_faces) == 1]
print("E4 boundary edges after delete", len(bes2))
try:
    r = bmesh.ops.holes_fill(bm, edges=bes2, sides=0)
    print("E4 holes_fill ->", stats(bm), "faces", len(r.get("faces", [])))
except Exception as ex:
    print("E4 holes_fill exception", ex)
sys.stdout.flush()
