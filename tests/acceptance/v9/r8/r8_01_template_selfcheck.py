"""Self-overlap check for an official base cage, using its unchanged rest mesh.

This is an internal candidate-quality probe, not R8-01 acceptance. Triangles are
BVH-overlapped against themselves; pairs sharing any vertex (normal adjacency)
are excluded. The supplied arrays are already in R7-aligned coordinates for the
realistic mesh; positional overlap counts are invariant under that rigid scale
only up to intersection tolerance, so the raw base is also reported.
"""
import argparse
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from r8_01_arm_project_probe import tri_overlaps  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--arrays', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    a = json.loads(Path(args.arrays).read_text(encoding='utf-8'))
    v = np.array(a['vertices'], dtype=np.float64)
    # Center like the wire views only to avoid huge asset-library x offsets;
    # only non-uniform scale would affect geometric overlap, translation does not.
    v[:, 0] -= (v[:, 0].min() + v[:, 0].max()) / 2
    v[:, 1] -= (v[:, 1].min() + v[:, 1].max()) / 2
    faces = [tuple(int(i) for i in f['verts']) for f in a['faces']]
    fs = [int(f['faceSet']) for f in a['faces']]
    result = tri_overlaps(v, faces, fs)
    report = {'object': a.get('object'), 'phase': 'base-cage self-overlap screen; not R8-01 acceptance',
              'vertices': len(v), 'faces': len(faces), 'selfOverlap': result}
    Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print('TEMPLATE_SELFCHECK', json.dumps({'object': a.get('object'), **result}, ensure_ascii=False))


if __name__ == '__main__':
    main()
