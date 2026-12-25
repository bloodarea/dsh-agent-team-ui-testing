"""R5-02 head v6 diagnostic: are the glasses their own UV islands?

Opens the v5 zones blend (material slots already carry frame/lens/skin/hair) and runs
Blender's C-side UV-linked selection from one seed face per zone:

    deselect all -> select one face -> mesh.select_linked(delimit={'UV'}) -> count

If the lens/frame selection stays small and local, the glasses ARE separate UV islands
and v6 can assign frame/lens by island id (deterministic, no brightness threshold).
If the selection swallows skin/hair, they are not separated and v6 must use the (u,v)
ROI + plane/depth gate instead.

CLI: blender -b --factory-startup --python-exit-code 1 --python tripo_uv_islands_v6.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bmesh
import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v5/head_zones.blend'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v6'

ZONE_NAMES = {0: 'skin', 1: 'hair', 2: 'frame', 3: 'lens', 4: 'sclera', 5: 'iris',
              6: 'pupil', 7: 'lip', 8: 'brow_lash'}


def sel_count(me):
    bm = bmesh.from_edit_mesh(me)
    n = sum(1 for f in bm.faces if f.select)
    bm.free()
    return n


def sel_bbox(me):
    bm = bmesh.from_edit_mesh(me)
    idx = [f.index for f in bm.faces if f.select]
    bm.free()
    if not idx:
        return None
    pts = np.array([me.polygons[i].center[:] for i in idx], dtype=np.float64)
    return [[round(float(v), 3) for v in pts.min(axis=0)], [round(float(v), 3) for v in pts.max(axis=0)]]


def pick_seed(me, mat_idx):
    mi = np.empty(len(me.polygons), dtype=np.int32)
    me.polygons.foreach_get('material_index', mi)
    ids = np.nonzero(mi == mat_idx)[0]
    if not len(ids):
        return None
    return int(ids[len(ids) // 2])


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(SRC))
    obj = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
    me = obj.data
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    nf = len(me.polygons)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)

    out = {'source': str(SRC.relative_to(ROOT)), 'faces': int(nf), 'probes': {}}
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='DESELECT')
    bpy.ops.object.mode_set(mode='OBJECT')

    for mat_idx in (3, 2, 0, 1):          # lens, frame, skin, hair
        seed = pick_seed(me, mat_idx)
        if seed is None:
            continue
        bpy.ops.object.mode_set(mode='OBJECT')
        me.polygons.foreach_set('select', np.zeros(nf, dtype=bool))
        me.polygons[seed].select = True
        me.edges.foreach_set('select', np.zeros(len(me.edges), dtype=bool))
        me.vertices.foreach_set('select', np.zeros(len(me.vertices), dtype=bool))
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_linked(delimit={'UV'})
        n = sel_count(me)
        bb = sel_bbox(me)
        bpy.ops.object.mode_set(mode='OBJECT')
        out['probes'][ZONE_NAMES[mat_idx]] = {'seed_face': seed, 'linked_faces': int(n),
                                              'fraction_of_mesh': round(n / nf, 5), 'bbox': bb}
        print('UVPROBE %-10s seed %7d -> linked %8d (%.3f%% of mesh)' % (
            ZONE_NAMES[mat_idx], seed, n, 100.0 * n / nf))

    # count islands from unassigned faces (cap at 60 so this cannot run away)
    assigned = np.zeros(nf, dtype=bool)
    islands = 0
    sizes = []
    while islands < 60:
        bpy.ops.object.mode_set(mode='OBJECT')
        free = np.nonzero(~assigned)[0]
        if not len(free):
            break
        seed = int(free[0])
        me.polygons.foreach_set('select', np.zeros(nf, dtype=bool))
        me.edges.foreach_set('select', np.zeros(len(me.edges), dtype=bool))
        me.vertices.foreach_set('select', np.zeros(len(me.vertices), dtype=bool))
        me.polygons[seed].select = True
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_linked(delimit={'UV'})
        bm = bmesh.from_edit_mesh(me)
        idx = np.array([f.index for f in bm.faces if f.select], dtype=np.int64)
        bm.free()
        bpy.ops.object.mode_set(mode='OBJECT')
        if not len(idx):
            assigned[seed] = True
            continue
        assigned[idx] = True
        sizes.append(int(len(idx)))
        islands += 1
    out['islands'] = {'count_capped_at_60': islands, 'complete': bool(assigned.all()),
                      'sizes': sorted(sizes, reverse=True)[:20],
                      'largest_fraction': round(max(sizes) / nf, 4) if sizes else None}
    (OUT / 'uv_islands.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    print('UV_ISLANDS_OK ' + json.dumps({'islands': out['islands']['count_capped_at_60'],
                                         'complete': out['islands']['complete'],
                                         'probes': {k: v['linked_faces'] for k, v in out['probes'].items()}}))


if __name__ == '__main__':
    main()
