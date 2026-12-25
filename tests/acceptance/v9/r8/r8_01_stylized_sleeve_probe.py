"""Extract a +Y sleeve exterior screening surface from locked R7 CLOTHING.

The rule is geometric only (z-band plus a silhouette gap threshold, found by
histograms); it is not semantic truth and not acceptance evidence. Saves
selected triangles in R7 world coordinates for the constrained arm experiment.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
E = ROOT / 'tests/acceptance/evidence/v9/r8/r8-01/template-probe'
EXPECTED = '22166252a47dd2684ea036360c2153a7f310d2932c9254400d4862af0770eb51'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    with Path(bpy.data.filepath).open('rb') as stream:
        sha = hashlib.file_digest(stream, 'sha256').hexdigest()
    if sha != EXPECTED:
        raise RuntimeError('source SHA mismatch')
    obj = bpy.data.objects['CLOTHING']
    mesh = obj.data
    mat = np.array(obj.matrix_world, dtype=np.float64)
    loc = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get('co', loc)
    world = loc.reshape(-1, 3).astype(np.float64) @ mat[:3, :3].T + mat[:3, 3]
    loops = np.empty(len(mesh.loops), dtype=np.int32)
    mesh.loops.foreach_get('vertex_index', loops)
    starts = np.empty(len(mesh.polygons), dtype=np.int32)
    totals = np.empty(len(mesh.polygons), dtype=np.int32)
    mesh.polygons.foreach_get('loop_start', starts)
    mesh.polygons.foreach_get('loop_total', totals)
    if not np.all(totals == 3) or not np.array_equal(starts, np.arange(0, len(loops), 3)):
        raise RuntimeError('Expected an all-triangle, contiguous loop CLOTHING mesh')
    tris = loops.reshape(-1, 3)
    x, y, z = world.T
    threshold = np.maximum(.066, .105 - .30 * (z - .07))
    vm = (z >= .075) & (z <= .210) & (y > threshold) & (y < .19) & (x > -.09) & (x < .09)
    tri_mask = vm[tris].all(axis=1)
    selected = tris[tri_mask]
    used = np.unique(selected)
    remap = np.full(len(world), -1, dtype=np.int32)
    remap[used] = np.arange(len(used), dtype=np.int32)
    out_tris = remap[selected]
    out_world = world[used]
    out = Path(args.out)
    np.savez_compressed(out / 'target-sleeve.npz', vertices=out_world.astype(np.float32),
                        triangles=out_tris.astype(np.int32))
    report = {'phase': 'geometric +Y sleeve envelope screening surface; not semantic truth, not acceptance',
              'source': bpy.data.filepath, 'sourceSha256': sha, 'object': obj.name,
              'rule': {'z': [.075, .210], 'yAbove': 'max(.066, .105-.30*(z-.07))', 'yBelow': .19,
                       'xOpen': [-.09, .09], 'triangles': 'all three vertices satisfy mask'},
              'clothVertices': len(world), 'clothTriangles': len(tris),
              'selectedTriangles': int(len(selected)), 'uniqueVertices': int(len(used)),
              'boundsMin': out_world.min(0).tolist(), 'boundsMax': out_world.max(0).tolist(),
              'file': str(out / 'target-sleeve.npz')}
    (out / 'target-sleeve.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print('SLEEVE_EXTRACT', json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
