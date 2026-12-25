"""R5 step: analyze the 8 connected components of the anime C(1e-6) welded base.

Colours each component id, reports area/centroid/bbox/boundary edges+coords,
verifies per-corner UV equality between before-weld and after-weld,
and writes the JSON (no further weld threshold changes).
"""
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
import bmesh
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
GLB = ROOT / 'tests/acceptance/evidence/v9/bodies/r3/anime-paint/textured.glb'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-c-components-v1'
OUT.mkdir(parents=True, exist_ok=True)


def uv_corners(me):
    """dict keyed by polygon centroid (rounded) -> sorted tuple of rounded UV corners."""
    layer = me.uv_layers.active.data
    out = {}
    for p in me.polygons:
        c = p.center
        key = (round(c.x, 4), round(c.y, 4), round(c.z, 4))
        uv = tuple(sorted((round(layer[i].uv[0], 6), round(layer[i].uv[1], 6))
                          for i in range(p.loop_start, p.loop_start + p.loop_total)))
        out[key] = uv
    return out


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(GLB))
    obj = next(o for o in bpy.context.scene.objects if o.type == 'MESH')
    me = obj.data
    uv_before = uv_corners(me)

    # C(1e-6): boundary-vertex-only weld
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bverts = [v for v in bm.verts if any(e.is_boundary for e in v.link_edges)]
    bmesh.ops.remove_doubles(bm, verts=bverts, dist=1e-6)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    for f in bm.faces:
        f.smooth = True
    bm.to_mesh(me)
    bm.free()
    me.update()
    uv_after = uv_corners(me)

    # UV consistency: match polygons by centroid (order-independent), compare corner UVs
    common = set(uv_before) & set(uv_after)
    same = sum(1 for k in common if uv_before[k] == uv_after[k])
    diff = [{'centroid': list(k), 'before': uv_before[k], 'after': uv_after[k]}
            for k in common if uv_before[k] != uv_after[k]][:5]
    uv_check = {'polygonsBefore': len(uv_before), 'polygonsAfter': len(uv_after),
                'matchedByCentroid': len(common), 'identicalCornerUV': same,
                'differentCornerUV': len(common) - same, 'diffSample': diff,
                'uvBeforeOnly': len(set(uv_before) - set(uv_after)),
                'uvAfterOnly': len(set(uv_after) - set(uv_before))}

    # components
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    nv = len(bm.verts)
    parent = list(range(nv))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for e in bm.edges:
        a, b = find(e.verts[0].index), find(e.verts[1].index)
        if a != b:
            parent[a] = b
    comp_roots = sorted({find(i) for i in range(nv)})
    comps = {r: {'verts': 0, 'faces': 0, 'area': 0.0, 'boundary': 0,
                 'lo': [1e9] * 3, 'hi': [-1e9] * 3} for r in comp_roots}
    for v in bm.verts:
        c = comps[find(v.index)]
        c['verts'] += 1
        for i in range(3):
            c['lo'][i] = min(c['lo'][i], v.co[i])
            c['hi'][i] = max(c['hi'][i], v.co[i])
    for f in bm.faces:
        c = comps[find(f.verts[0].index)]
        c['faces'] += 1
        c['area'] += f.calc_area()
    boundary_coords = []
    for e in bm.edges:
        if len(e.link_faces) == 1:
            c = comps[find(e.verts[0].index)]
            c['boundary'] += 1
            boundary_coords.append([round(e.verts[0].co.x, 4), round(e.verts[0].co.y, 4),
                                    round(e.verts[0].co.z, 4),
                                    round(e.verts[1].co.x, 4), round(e.verts[1].co.y, 4),
                                    round(e.verts[1].co.z, 4)])
    total = sum(c['area'] for c in comps.values())
    rows = []
    for r, c in comps.items():
        rows.append({'id': r, 'verts': c['verts'], 'faces': c['faces'],
                     'area': round(c['area'], 6),
                     'areaShare': round(c['area'] / total, 5) if total else None,
                     'boundaryEdges': c['boundary'],
                     'bbox': [round(x, 4) for x in c['lo'] + c['hi']],
                     'size': [round(c['hi'][i] - c['lo'][i], 4) for i in range(3)]})
    rows.sort(key=lambda r: -r['area'])
    for i, r in enumerate(rows):
        r['rank'] = i
    bm.free()

    rep = {'schema': 'v9_r5_anime_c_components.v1',
           'glb': str(GLB.relative_to(ROOT)), 'weldEps': 1e-6,
           'componentCount': len(rows), 'boundaryEdgeTotal': len(boundary_coords),
           'components': rows, 'boundaryEdgeCoords': boundary_coords,
           'uvCornerCheck': uv_check}
    (OUT / 'components.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2),
                                          encoding='utf-8')
    print('ANIME_C_COMPONENTS_OK', len(rows), len(boundary_coords), same, uv_check['differentCornerUV'])
    for r in rows:
        print('  comp', r['rank'], r['faces'], r['area'], r['areaShare'], r['boundaryEdges'],
              r['size'])


if __name__ == '__main__':
    main()
