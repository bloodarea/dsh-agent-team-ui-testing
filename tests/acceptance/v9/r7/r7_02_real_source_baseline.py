"""Is the 124-pair source/source crossing pre-existing in the untouched merged mesh?

Rebuilds the same local window on the original mesh (rim bbox + 3 mm), counts
non-adjacent triangle crossings, and re-tests every source/source pair dumped by
the parts-build geometry check against the original triangles.
"""
import json
import os
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import r7_02_real_frame as F


def main():
    cache, pairs_json, partition_json, out_json = map(Path, sys.argv[sys.argv.index('--') + 1:])
    part = json.loads(partition_json.read_text(encoding='utf-8'))
    ann = json.loads(Path(part['native_frame']['annotation']).read_text(encoding='utf-8'))
    co = np.memmap(cache / 'd1058.bin', mode='r', dtype='<f4').reshape(-1, 3)
    tri = np.memmap(cache / 'd1061.bin', mode='r', dtype='<i4').reshape(-1, 3)
    ids = np.concatenate([np.arange(a, a + n, dtype='<i4') for a, n in ann['ranges']])
    loops = list(F.cycles(F.census(tri[ids], len(co)), co))
    rim = np.unique(np.concatenate([np.asarray(lp) for lp in loops]))
    rim_mm = co[rim].astype(np.float64) * 1000
    lo, hi = rim_mm.min(0) - 3.0, rim_mm.max(0) + 3.0

    near = np.zeros(len(tri), bool)
    for i in range(0, len(tri), 500000):
        j = slice(i, i + 500000)
        cen = co[tri[j]].astype(np.float64).mean(1) * 1000
        near[j] = np.all((cen >= lo) & (cen <= hi), axis=1)
    faces = np.flatnonzero(near)
    used = np.unique(tri[faces].ravel())
    remap = np.full(len(co), -1, np.int64)
    remap[used] = np.arange(len(used), dtype=np.int64)
    pts = co[used].astype(np.float64)
    ft = remap[tri[faces]]
    tree = BVHTree.FromPolygons(pts.tolist(), ft.tolist(), all_triangles=True, epsilon=0.)
    pairs = np.array(tree.overlap(tree), dtype=np.int32).reshape(-1, 2)
    pairs = pairs[pairs[:, 0] < pairs[:, 1]]
    share = (ft[pairs[:, 0], :, None] == ft[pairs[:, 1], None, :]).any(axis=(1, 2))
    nonadj = pairs[~share]

    dump = json.loads(pairs_json.read_text(encoding='utf-8'))
    expected = [tuple(p['source_ids']) for p in dump['pairs'] if p['classes'] == 'source/source']
    m = np.searchsorted(faces, np.asarray(expected, dtype=np.int64))
    if np.any(m >= len(faces)) or not np.array_equal(faces[m], np.asarray(expected, dtype=np.int64)):
        raise ValueError('dumped source face is outside the source window')
    # re-test each expected pair on the original triangles
    keys = {tuple(sorted(p.tolist())) for p in nonadj}
    found, missing = [], []
    for p in expected:
        ia = int(np.searchsorted(faces, p[0]))
        ib = int(np.searchsorted(faces, p[1]))
        (found if tuple(sorted((ia, ib))) in keys else missing).append(p)
    report = {
        'schema': 'r7_02_real_source_baseline.v1',
        'source_mesh': str(cache / 'd1058.bin'), 'annotation': part['native_frame']['annotation'],
        'window_mm': {'min': np.round(lo, 3).tolist(), 'max': np.round(hi, 3).tolist(),
                      'rule': 'face centroid inside the contact-rim bounding box + 3 mm'},
        'window_faces': int(len(faces)), 'window_vertices': int(len(used)),
        'nonadjacent_crossings_in_source_window': int(len(nonadj)),
        'expected_source_source_pairs_from_build': len(expected),
        'expected_pairs_found_in_original_mesh': len(found),
        'expected_pairs_missing': [list(p) for p in missing][:20],
        'verdict': ('pre-existing: every source/source crossing of the build already exists '
                    'between the same untouched triangles in the merged source mesh'
                    if len(found) == len(expected) else
                    'NOT all pre-existing: see expected_pairs_missing'),
    }
    out_json.write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')
    print('SOURCE_BASELINE', json.dumps({k: report[k] for k in (
        'window_faces', 'nonadjacent_crossings_in_source_window',
        'expected_source_source_pairs_from_build', 'expected_pairs_found_in_original_mesh')}),
        'verdict', report['verdict'], flush=True)
    os._exit(0)


if __name__ == '__main__':
    main()
