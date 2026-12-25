"""Inspect the single degenerate triangle left by the cleanup pass and test dissolving it."""
import sys

import bmesh
import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=argv[0], load_ui=False, use_scripts=False)
me = [o for o in bpy.data.objects if o.type == "MESH"][0].data
bm = bmesh.new()
bm.from_mesh(me)
bm.faces.ensure_lookup_table()
deg = [f for f in bm.faces if f.calc_area() < 1e-14]
print("DEGENERATE", len(deg), "has dissolve_degenerate:", hasattr(bmesh.ops, "dissolve_degenerate"))
for f in deg:
    print("  face", f.index, "area", f.calc_area(), "verts", [(v.index, tuple(round(c, 5) for c in v.co)) for v in f.verts],
          "mat", f.material_index)


def stats(bm):
    inc = {}
    for e in bm.edges:
        inc[len(e.link_faces)] = inc.get(len(e.link_faces), 0) + 1
    return inc


if deg and hasattr(bmesh.ops, "dissolve_degenerate"):
    try:
        r = bmesh.ops.dissolve_degenerate(bm, dist=1e-6, edges=list(bm.edges))
        print("dissolve result", r if r is None else "ok")
        print("after dissolve incidence", stats(bm))
    except Exception as ex:
        print("dissolve exception", repr(ex))
sys.stdout.flush()
