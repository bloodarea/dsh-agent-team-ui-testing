"""Probe: does a small uniform shrink of the Body reduce body/cloth intersection?"""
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


def mesh_data(obj):
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    verts = [mw @ v.co for v in me.vertices]
    faces = [tuple(p.vertices) for p in me.polygons]
    ev.to_mesh_clear()
    return verts, faces


body = bpy.data.objects['Body']
bv, bf = mesh_data(body)
clothes = [o for o in bpy.context.scene.objects if o.type == 'MESH' and o.name.startswith('Cloth.')]
cb = {}
for o in clothes:
    v, f = mesh_data(o)
    cb[o.name] = BVHTree.FromPolygons(v, f)

cx = sum(v.x for v in bv) / len(bv)
cz = sum(v.z for v in bv) / len(bv)
res = {}
for s in (1.0, 0.995, 0.99, 0.98, 0.97):
    v2 = [Vector((cx + (v.x - cx) * s, v.y * s, cz + (v.z - cz) * s)) for v in bv]
    bt = BVHTree.FromPolygons(v2, bf)
    total = hits = 0
    for name, tree in cb.items():
        n = len(bt.overlap(tree))
        total += n
        if n:
            hits += 1
    res[str(s)] = {'pairs': total, 'objectsWithOverlap': hits}
    print('SCALE', s, total, hits)
out.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding='utf-8')
print('SCALE_PROBE_OK')
