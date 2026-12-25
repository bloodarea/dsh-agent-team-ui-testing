"""Detail one non-manifold cluster and the boundary loop: vertices / faces / adjacency."""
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
bn_edges = [e for e in bm.edges if len(e.link_faces) == 1]


def desc(f):
    return "f%d area=%.2e verts=[%s]" % (f.index, f.calc_area(),
                                          ",".join(str(v.index) for v in f.verts))


# cluster NM edges by connectivity through shared faces
sel = {e.index: e for e in nm_edges}
for e in nm_edges:
    z = sum(v.co.z for v in e.verts) / 2
    if 0.31 < z < 0.35:
        print("NE", e.index, "verts", [v.index for v in e.verts], "z", round(z, 4))
        for f in e.link_faces:
            print("   ", desc(f))

print("--- boundary loop ---")
for e in bn_edges:
    print("BE", e.index, "verts", [v.index for v in e.verts],
          "z", round(sum(v.co.z for v in e.verts) / 2, 4), "faces", [f.index for f in e.link_faces])
# for boundary vertices: list all link faces
bverts = set()
for e in bn_edges:
    for v in e.verts:
        bverts.add(v)
for v in bverts:
    print("BV", v.index, tuple(round(c, 4) for c in v.co), "deg", len(v.link_edges),
          "faces", [f.index for f in v.link_faces])
sys.stdout.flush()
