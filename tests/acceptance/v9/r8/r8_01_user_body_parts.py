"""Extract read-only per-material summaries and skin-material arrays from supplied MMD mesh."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import bpy
import numpy as np


SKIN_MATERIALS = {'Body', 'Body2', 'Head', 'HeadInner', 'facepart', 'EyeWhite', 'Eye', 'Teeth', 'Tongue', 'MouthInner'}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = Path(args.out)
    obj = bpy.data.objects['Kanade-Original-Skin-Base_mesh']
    mesh = obj.data
    mat = np.array(obj.matrix_world, dtype=np.float64)
    n = len(mesh.vertices)
    co = np.empty(n * 3, dtype=np.float32); mesh.vertices.foreach_get('co', co)
    world = co.reshape(-1, 3).astype(np.float64) @ mat[:3, :3].T + mat[:3, 3]
    loops = np.empty(len(mesh.loops), dtype=np.int32); mesh.loops.foreach_get('vertex_index', loops)
    starts = np.empty(len(mesh.polygons), dtype=np.int32); mesh.polygons.foreach_get('loop_start', starts)
    totals = np.empty(len(mesh.polygons), dtype=np.int32); mesh.polygons.foreach_get('loop_total', totals)
    idx = np.empty(len(mesh.polygons), dtype=np.int32); mesh.polygons.foreach_get('material_index', idx)
    if not np.all(totals == 3):
        raise RuntimeError('not all triangles')
    tris = loops.reshape(-1, 3)
    mats = [s.material.name if s.material else None for s in obj.material_slots]
    result = {'source': bpy.data.filepath, 'object': obj.name, 'all': {'vertices': len(world),
              'triangles': len(tris), 'boundsMin': world.min(0).tolist(), 'boundsMax': world.max(0).tolist()},
              'materials': [], 'skinSelected': []}
    skin_tris = []
    for mi, name in enumerate(mats):
        sel = idx == mi
        fs = tris[sel]
        used = np.unique(fs)
        p = world[used]
        bmin = p.min(0).tolist() if len(p) else None
        bmax = p.max(0).tolist() if len(p) else None
        row = {'slot': mi, 'name': name, 'triangles': int(sel.sum()), 'vertices': int(len(used)),
               'boundsMin': bmin, 'boundsMax': bmax,
               'isSkinLike': name in SKIN_MATERIALS}
        result['materials'].append(row)
        if name in SKIN_MATERIALS:
            result['skinSelected'].append(name)
            skin_tris.append(fs)
    all_skin_tris = np.concatenate(skin_tris) if skin_tris else np.zeros((0, 3), np.int32)
    used = np.unique(all_skin_tris)
    remap = np.full(n, -1, dtype=np.int32); remap[used] = np.arange(len(used), dtype=np.int32)
    np.savez_compressed(out, vertices=world[used].astype(np.float32), triangles=remap[all_skin_tris].astype(np.int32),
                        material_index=idx[np.isin(idx, [i for i, x in enumerate(mats) if x in SKIN_MATERIALS])])
    result['skinSubset'] = {'names': result['skinSelected'], 'triangles': int(len(all_skin_tris)),
                            'vertices': int(len(used)), 'boundsMin': world[used].min(0).tolist(),
                            'boundsMax': world[used].max(0).tolist(), 'arrays': str(out)}
    out.with_suffix('.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print('USER_BODY_PARTS', json.dumps(result['skinSubset'], ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
