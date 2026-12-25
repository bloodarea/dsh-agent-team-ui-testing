"""Probe: distance of Body vertices to the union of Cloth surfaces (for mask threshold)."""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

blend = Path(sys.argv[sys.argv.index('--') + 1])
out = Path(sys.argv[sys.argv.index('--') + 2])

bpy.ops.wm.open_mainfile(filepath=str(blend.resolve()))
dg = bpy.context.evaluated_depsgraph_get()


def mesh(obj):
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    v = [mw @ x.co for x in me.vertices]
    f = [tuple(p.vertices) for p in me.polygons]
    ev.to_mesh_clear()
    return v, f


bv, bf = mesh(bpy.data.objects['Body'])
allv, allf = [], []
for o in bpy.context.scene.objects:
    if o.type == 'MESH' and o.name.startswith('Cloth.'):
        v, f = mesh(o)
        off = len(allv)
        allv += v
        allf += [tuple(i + off for i in face) for face in f]
bt = BVHTree.FromPolygons(allv, allf)
dists = []
for v in bv:
    hit = bt.find_nearest(v)
    dists.append(hit[3] if hit and hit[0] is not None else 1e9)
res = {}
for t in (0.002, 0.005, 0.01, 0.02, 0.03):
    res[str(t)] = sum(1 for d in dists if d <= t)
res['totalBodyVerts'] = len(dists)
out.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding='utf-8')
print('MASK_PROBE', res)
