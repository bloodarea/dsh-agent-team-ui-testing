"""Delete the 7 floating fragments of the anime C(1e-6) base, keep the main shell.

No extra weld: the fragments are separate connected components of the C base.
Writes anime_c_clean.glb and clean-report.json.
"""
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
import bmesh

ROOT = Path(__file__).resolve().parents[4]
GLB = ROOT / 'tests/acceptance/evidence/v9/bodies/r3/anime-paint/textured.glb'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-c-components-v1'
OUT.mkdir(parents=True, exist_ok=True)


def components(bm):
    n = len(bm.verts)
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for e in bm.edges:
        a, b = find(e.verts[0].index), find(e.verts[1].index)
        if a != b:
            parent[a] = b
    return find


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(GLB))
    obj = next(o for o in bpy.context.scene.objects if o.type == 'MESH')
    me = obj.data

    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bverts = [v for v in bm.verts if any(e.is_boundary for e in v.link_edges)]
    bmesh.ops.remove_doubles(bm, verts=bverts, dist=1e-6)
    bm.verts.ensure_lookup_table()
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    find = components(bm)

    # group faces by component; keep only the largest (by area)
    comp_of = {}
    for f in bm.faces:
        comp_of.setdefault(find(f.verts[0].index), []).append(f)
    areas = {r: sum(f.calc_area() for f in fs) for r, fs in comp_of.items()}
    main = max(areas, key=areas.get)
    drop = [f for r, fs in comp_of.items() if r != main for f in fs]
    n_drop_faces = len(drop)
    bmesh.ops.delete(bm, geom=drop, context='FACES')

    comps = len({find(v.index) for v in bm.verts})
    boundary = sum(1 for e in bm.edges if len(e.link_faces) == 1)
    nonman = sum(1 for e in bm.edges if len(e.link_faces) != 2)
    for f in bm.faces:
        f.smooth = True
    bm.to_mesh(me)
    bm.free()
    me.update()

    glb_out = OUT / 'anime_c_clean.glb'
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.export_scene.gltf(filepath=str(glb_out), export_format='GLB', use_selection=False)

    rep = {'schema': 'v9_r5_anime_c_clean.v1', 'sourceGlb': str(GLB.relative_to(ROOT)),
           'weldEps': 1e-6, 'componentsBefore': len(comp_of), 'fragmentsDropped': len(comp_of) - 1,
           'facesDropped': n_drop_faces,
           'facesAfter': len(me.polygons), 'vertsAfter': len(me.vertices),
           'componentsAfter': comps, 'boundaryEdgesAfter': boundary, 'nonManifoldAfter': nonman,
           'glb': str(glb_out.relative_to(ROOT))}
    (OUT / 'clean-report.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2),
                                            encoding='utf-8')
    print('ANIME_C_CLEAN_OK', json.dumps(rep))


if __name__ == '__main__':
    main()
