"""Compare ARAP candidate self-overlap PAIR SETS under one fixed triangulation.

BVH counts from BMesh's geometry-dependent quad triangulation are not enough:
same count can hide replaced pairs. Triangulate each mixed tri/quad cage once
by a fixed rule (triangle unchanged; quad (0,1,2)+(0,2,3)) for base and every
candidate. Pairs sharing any vertex are ordinary adjacency and excluded.
"""
import argparse
import json
from pathlib import Path
import sys

import bpy
from mathutils.bvhtree import BVHTree
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from r8_01_arm_project_probe import quant  # noqa: E402

E = ROOT / 'tests/acceptance/evidence/v9/r8/r8-01/template-probe'
CON = E / 'constrained'


def fixed_tris(faces):
    tris = []
    tri_face = []
    for fi, f in enumerate(faces):
        if len(f) == 3:
            tris.append(tuple(f))
            tri_face.append(fi)
        elif len(f) == 4:
            tris.append((f[0], f[1], f[2]))
            tri_face.append(fi)
            tris.append((f[0], f[2], f[3]))
            tri_face.append(fi)
        else:
            raise ValueError('unexpected face size')
    return tris, tri_face


def overlaps(verts, tris, tri_face, face_sets):
    tree = BVHTree.FromPolygons([tuple(p) for p in verts], tris, all_triangles=True)
    pairs = [tuple(sorted(p)) for p in tree.overlap(tree) if p[0] < p[1]]
    pairs = sorted(set(p for p in pairs if not (set(tris[p[0]]) & set(tris[p[1]]))))
    by = {}
    for i, j in pairs:
        key = '/'.join(map(str, sorted((face_sets[tri_face[i]], face_sets[tri_face[j]]))))
        by[key] = by.get(key, 0) + 1
    return set(pairs), {'count': len(pairs), 'byOriginalFaceSetPair': by, 'examples': pairs[:8]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    a = json.loads((E / 'stylized-female/template-arrays.json').read_text(encoding='utf-8'))
    faces = [tuple(int(i) for i in f['verts']) for f in a['faces']]
    face_sets = [int(f['faceSet']) for f in a['faces']]
    tris, tri_face = fixed_tris(faces)
    base_v = np.load(E / 'stylized-warp-trial-vertices.npy').astype(np.float64)
    base_pairs, base_info = overlaps(base_v, tris, tri_face, face_sets)
    report = {'phase': 'pair-set comparison under fixed triangulation; not acceptance',
              'triangulation': 'tri unchanged; quad => (0,1,2),(0,2,3); same triangle indices for all candidates',
              'triangles': len(tris), 'baseline': base_info, 'candidates': [], 'secondsNotes': 'see log'}
    for folder, weights in (('arap-screen-v2-no-cap', ['0.05', '0.2', '1']),
                            ('arap-screen-v2-cap8mm', ['0.2', '1', '5'])):
        for w in weights:
            path = CON / folder / ('candidate-wd-%s.npz' % w)
            c = np.load(path)
            v = c['vertices'].astype(np.float64)
            # Confirm the saved array is the same face list in the same order.
            f4 = c['faces4']
            parsed = [tuple(int(x) for x in row if x >= 0) for row in f4]
            if parsed != faces:
                raise RuntimeError('face order changed in ' + str(path))
            pairs, info = overlaps(v, tris, tri_face, face_sets)
            report['candidates'].append({
                'folder': folder, 'dataWeight': float(w), 'file': str(path),
                'count': info['count'], 'byOriginalFaceSetPair': info['byOriginalFaceSetPair'],
                'addedPairCount': len(pairs - base_pairs), 'removedPairCount': len(base_pairs - pairs),
                'commonPairCount': len(pairs & base_pairs), 'examplesAdded': sorted(pairs - base_pairs)[:8],
                'noNewOverlapPairs': not (pairs - base_pairs), 'examples': info['examples']})
            print('PAIR_COMPARE', folder, w, 'count', info['count'], 'added', len(pairs - base_pairs),
                  'removed', len(base_pairs - pairs), flush=True)
    Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print('PAIR_COMPARE_DONE', args.out, flush=True)


if __name__ == '__main__':
    main()
