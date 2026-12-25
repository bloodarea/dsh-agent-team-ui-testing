"""Read-only topology summary for saved candidate .blend files (background)."""
import json
from pathlib import Path
import sys

import bpy
import bmesh

args = sys.argv[sys.argv.index('--') + 1:]
src, out = Path(args[0]), Path(args[1])
bpy.ops.wm.open_mainfile(filepath=str(src))
rows = []
for obj in bpy.context.scene.objects:
    if obj.type != 'MESH':
        continue
    mesh = obj.data
    bm = bmesh.new()
    bm.from_mesh(mesh)
    quads = sum(len(f.verts) == 4 for f in bm.faces)
    tris = sum(len(f.verts) == 3 for f in bm.faces)
    ngons = sum(len(f.verts) > 4 for f in bm.faces)
    vals = {}
    poles = 0
    boundary = 0
    for v in bm.verts:
        n = len(v.link_edges)
        vals[n] = vals.get(n, 0) + 1
        if v.is_boundary:
            boundary += 1
        elif n != 4:
            poles += 1
    nonman = sum(not e.is_manifold for e in bm.edges)
    rows.append({'name': obj.name, 'verts': len(bm.verts), 'edges': len(bm.edges),
                 'faces': len(bm.faces), 'quads': quads, 'triangles': tris, 'ngons': ngons,
                 'quadRatio': quads / len(bm.faces) if bm.faces else 0,
                 'nonManifoldEdges': nonman, 'boundaryVerts': boundary, 'nonFourValenceInterior': poles,
                 'valence': {str(k): v for k, v in sorted(vals.items())}})
    bm.free()
summary = {
    'source': str(src), 'blender': bpy.app.version_string, 'objects': len(rows),
    'totals': {k: sum(r[k] for r in rows) for k in ('verts', 'faces', 'quads', 'triangles', 'ngons', 'nonManifoldEdges')},
    'quadRatio': sum(r['quads'] for r in rows) / max(1, sum(r['faces'] for r in rows)),
    'worstNonManifold': sorted(((r['nonManifoldEdges'], r['name']) for r in rows), reverse=True)[:5],
    'meshRows': rows,
}
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
print('TOPOLOGY_REPORT_OK', out, summary['totals'], round(summary['quadRatio'], 4))
