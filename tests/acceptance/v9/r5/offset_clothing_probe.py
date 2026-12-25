"""Probe: does a normal-offset of the clothing shells reduce body/cloth intersection?"""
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


def bvh_of(obj, offset=0.0):
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    verts = []
    for v in me.vertices:
        n = (mw.to_3x3() @ v.normal)
        if n.length > 0:
            n.normalize()
        verts.append(mw @ v.co + n * offset)
    faces = [tuple(p.vertices) for p in me.polygons]
    ev.to_mesh_clear()
    return BVHTree.FromPolygons(verts, faces)


body = bpy.data.objects['Body']
bt = bvh_of(body)
clothes = [o for o in bpy.context.scene.objects if o.type == 'MESH' and o.name.startswith('Cloth.')]
res = {}
for delta in (0.0, 0.002, 0.004, 0.006, 0.010):
    total = 0
    hits = 0
    for o in clothes:
        ot = bvh_of(o, delta)
        n = len(bt.overlap(ot))
        total += n
        if n:
            hits += 1
    res[str(delta)] = {'pairs': total, 'objectsWithOverlap': hits}
    print('DELTA', delta, total, hits)
out.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding='utf-8')
print('OFFSET_PROBE_OK')
