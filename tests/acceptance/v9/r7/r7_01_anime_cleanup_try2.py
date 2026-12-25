"""Round 2: combine holes_fill for the boundary loop with NM-face removal + refill."""
import sys

import bmesh
import bpy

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


def fill(bm, edges, tag):
    try:
        r = bmesh.ops.holes_fill(bm, edges=edges, sides=0)
        return len(r.get("faces", []))
    except Exception as ex:
        print(tag, "holes_fill exception", ex)
        return 0


# E5: boundary fix -> delete faces on NM edges -> holes_fill -> triangle_fill
bm = fresh()
bes = [e for e in bm.edges if len(e.link_faces) == 1]
fill(bm, bes, "E5a")
print("E5 after boundary fill:", stats(bm))
nm = [e for e in bm.edges if len(e.link_faces) > 2]
fs = set()
for e in nm:
    fs.update(e.link_faces)
print("E5 nm faces", len(fs))
bmesh.ops.delete(bm, geom=list(fs), context="FACES")
print("E5 after delete:", stats(bm))
bes = [e for e in bm.edges if len(e.link_faces) == 1]
n = fill(bm, bes, "E5b")
print("E5 holes_fill", n, "->", stats(bm))
bes = [e for e in bm.edges if len(e.link_faces) == 1]
if bes:
    try:
        r = bmesh.ops.triangle_fill(bm, use_beauty=True, use_dissolve=False, edges=bes)
        print("E5 triangle_fill ->", stats(bm), "new", len(r.get("geom", [])))
    except Exception as ex:
        print("E5 triangle_fill exception", ex)

# E6: delete ALL bad faces from the original state -> fill -> triangle_fill
bm = fresh()
bs = [e for e in bm.edges if len(e.link_faces) != 2]
fs = set()
for e in bs:
    fs.update(e.link_faces)
bmesh.ops.delete(bm, geom=list(fs), context="FACES")
bes = [e for e in bm.edges if len(e.link_faces) == 1]
fill(bm, bes, "E6a")
print("E6 after delete+fill:", stats(bm))
bes = [e for e in bm.edges if len(e.link_faces) == 1]
if bes:
    try:
        r = bmesh.ops.triangle_fill(bm, use_beauty=True, use_dissolve=False, edges=bes)
        print("E6 triangle_fill ->", stats(bm), "new", len(r.get("geom", [])))
    except Exception as ex:
        print("E6 triangle_fill exception", ex)
bes = [e for e in bm.edges if len(e.link_faces) == 1]
if bes:
    n = fill(bm, bes, "E6b")
    print("E6 holes_fill again", n, "->", stats(bm))
sys.stdout.flush()
