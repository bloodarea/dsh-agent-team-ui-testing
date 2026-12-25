"""UV triangle overlap check on compact low meshes via uniform-grid pair broad phase and SAT."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import time

from numba import njit
import numpy as np


@njit
def sat_overlap(a, b, epsilon):
    for triangle in (a, b):
        for j in range(3):
            d = triangle[(j + 1) % 3] - triangle[j]
            length = np.sqrt(d[0] ** 2 + d[1] ** 2)
            if length == 0:
                continue
            axis = np.array([d[1], -d[0]]) / length
            av = a[:, 0] * axis[0] + a[:, 1] * axis[1]
            bv = b[:, 0] * axis[0] + b[:, 1] * axis[1]
            if min(av.max(), bv.max()) - max(av.min(), bv.min()) <= epsilon:
                return False
    return True


def measure(uv, epsilon, grid_side):
    uv = np.asarray(uv, dtype=np.float64)
    grid = defaultdict(list)
    tested, overlaps, degenerate = 0, 0, 0
    examples = []
    touched = set()
    min_uv, max_uv = uv.min(axis=1), uv.max(axis=1)
    for i, tri in enumerate(uv):
        a, b = tri[1] - tri[0], tri[2] - tri[0]
        if abs(a[0] * b[1] - a[1] * b[0]) <= 1e-16:
            degenerate += 1
            continue
        lo = np.floor(min_uv[i] * grid_side).astype(int)
        hi = np.floor(max_uv[i] * grid_side).astype(int)
        cells = [(x, y) for x in range(lo[0], hi[0] + 1) for y in range(lo[1], hi[1] + 1)]
        candidates = {j for cell in cells for j in grid[cell]}
        for j in candidates:
            if np.any(np.minimum(max_uv[i], max_uv[j]) - np.maximum(min_uv[i], min_uv[j]) <= epsilon):
                continue
            tested += 1
            if sat_overlap(tri, uv[j], epsilon):
                overlaps += 1
                touched.update((i, j))
                if len(examples) < 30:
                    examples.append([j, i])
        for cell in cells:
            grid[cell].append(i)
    return {'triangles': len(uv), 'degenerateSkipped': degenerate, 'broadPhaseGridSide': grid_side,
            'pairTests': tested, 'positiveInteriorOverlapPairs': overlaps, 'facesWithOverlap': len(touched),
            'examples': examples, 'epsilonInUvUnits': epsilon,
            'method': 'all triangle AABB-overlap candidates from exact grid bins; convex SAT separating axes in float64; intervals crossing <= epsilon are classified as touching'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('uv', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--epsilon', type=float, default=1e-8)
    p.add_argument('--grid', type=int, default=128)
    a = p.parse_args()
    start = time.monotonic()
    result = measure(np.load(a.uv), a.epsilon, a.grid)
    result['input'] = str(a.uv)
    result['elapsedSeconds'] = time.monotonic() - start
    a.output.write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
