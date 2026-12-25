"""Measure body vs clothing interpenetration in the realistic candidate (BVH overlap)."""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

blend = Path(sys.argv[sys.argv.index('--') + 1])
out = Path(sys.argv[sys.argv.index('--') + 2])

bpy.ops.wm.open_mainfile(filepath=str(blend.resolve()))
dg = bpy.context.evaluated_depsgraph_get()


def bvh(obj):
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    verts = [mw @ v.co for v in me.vertices]
    faces = [tuple(p.vertices) for p in me.polygons]
    ev.to_mesh_clear()
    return BVHTree.FromPolygons(verts, faces), verts, faces


body = bpy.data.objects['Body']
bt, bv, bf = bvh(body)
clothes = [o for o in bpy.context.scene.objects
           if o.type == 'MESH' and o.name.startswith('Cloth.')]
rows = []
for o in clothes:
    ot, ov, of = bvh(o)
    pairs = bt.overlap(ot)
    if not pairs:
        continue
    # where are the intersecting locations (world bbox of involved body verts)
    idx = {p[0] for p in pairs}
    pts = [bv[i] for i in idx]
    lo = [round(min(p[i] for p in pts), 3) for i in range(3)]
    hi = [round(max(p[i] for p in pts), 3) for i in range(3)]
    rows.append({'object': o.name, 'overlapPairs': len(pairs),
                 'bodyVertsInvolved': len(idx), 'bbox': lo + hi})
rows.sort(key=lambda r: -r['overlapPairs'])
report = {'blend': str(blend), 'body': 'Body', 'clothObjects': len(clothes),
          'objectsWithOverlap': len(rows), 'rows': rows}
out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print('INTERSECTION_CHECK_OK', len(rows), 'objects',
      sum(r['overlapPairs'] for r in rows), 'pairs')
for r in rows[:12]:
    print('  ', r['object'], r['overlapPairs'], r['bodyVertsInvolved'], r['bbox'])
