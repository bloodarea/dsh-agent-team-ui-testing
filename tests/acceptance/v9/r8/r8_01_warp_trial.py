"""Exploratory non-rigid alignment of the CC0 realistic base cage to R7 clothing.

This is a feasibility probe, not an R8-01 candidate or acceptance result. It
uses only nearest points in the real R7 CLOTHING vertex cloud; distances are
not surface distances and the candidate has not been projected or deformed.
The target orientation is +X front, +Y left/right, +Z up. The warp is a
deliberate, simple trial: global height scale + width scale + a monotone
two-knot height map chosen from template shoulder/wrist boundaries and the
R7 sleeve silhouette, not an optimized fit.
"""
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[4]
E = ROOT / 'tests/acceptance/evidence/v9/r8/r8-01/template-probe'
ARRAYS = E / 'female/template-arrays.json'
CLOTH = E / 'target/target-clothing-world.npy'


def quantiles(d):
    return {k: float(v) for k, v in zip(
        ('p00', 'p25', 'p50', 'p75', 'p90', 'p95', 'p99', 'max'),
        np.quantile(d, [0, .25, .5, .75, .9, .95, .99, 1]))}


def main():
    a = json.loads(ARRAYS.read_text(encoding='utf-8'))
    raw = np.array(a['vertices'], dtype=np.float64)
    raw[:, 0] -= (raw[:, 0].min() + raw[:, 0].max()) / 2
    raw[:, 1] -= (raw[:, 1].min() + raw[:, 1].max()) / 2
    target = np.load(E / 'target/target-skin-world.npy').astype(np.float64)
    s = (target[:, 2].max() - target[:, 2].min()) / (raw[:, 2].max() - raw[:, 2].min())
    zoff = target[:, 2].min() - raw[:, 2].min() * s
    # Orient to R7: width X -> Y, depth Y -> X (front becomes +X).
    base = np.column_stack((-raw[:, 1], raw[:, 0], raw[:, 2])) * s
    base[:, 2] += zoff
    # R7 clothing is a dressed exterior; target SKIN is fragmented and covers
    # exposed parts only.  For the arm-length/shape experiment use CLOTHING.
    cloth = np.load(CLOTH).astype(np.float64)
    tree = cKDTree(cloth)
    d0, _ = tree.query(base, k=1)

    y_scale = .68
    w = base.copy()
    w[:, 1] *= y_scale
    z = w[:, 2]
    k1, k2, t1, t2 = .069, .305, .060, .190
    top = float(target[:, 2].max())
    out = z.copy()
    bottom = float(base[:, 2].min())
    # Anchor the bottom and interpolate continuously to the wrist knot.  A jump
    # at .069 -> .060 would fold a 9 mm band back over itself.
    low = z < k1
    out[low] = bottom + (z[low] - bottom) / (k1 - bottom) * (t1 - bottom)
    mid = (z >= k1) & (z < k2)
    out[mid] = t1 + (z[mid] - k1) / (k2 - k1) * (t2 - t1)
    high = z >= k2
    out[high] = t2 + (z[high] - k2) / (base[:, 2].max() - k2) * (top - t2)
    w[:, 2] = out
    d1, nearest = tree.query(w, k=1)

    sets = defaultdict(set)
    for face in a['faces']:
        sets[face['faceSet']].update(face['verts'])
    labels = {21: 'upperArm', 12: 'forearm', 9: 'hand', 1: 'torso', 17: 'head',
              19: 'pelvisBand', 18: 'lowerTorsoBand', 15: 'thigh', 14: 'foot'}
    region = {}
    for sid, name in labels.items():
        ix = np.array(sorted(sets[sid]))
        region[name] = {'faceSet': sid, 'vertices': len(ix),
                        'nearestClothingVertexDistance_before': quantiles(d0[ix]),
                        'nearestClothingVertexDistance_after': quantiles(d1[ix]),
                        'nearestClothingZ_afterP50': float(np.median(cloth[nearest[ix], 2]))}
    report = {
        'phase': 'exploratory global alignment only; not fitted/projected and not R8-01 acceptance evidence',
        'sourceTemplate': {'file': 'Blender official Human Base Meshes v1.4.1',
                           'collection': 'Body Female - Realistic', 'object': 'GEO-body_female_realistic'},
        'targetCloud': {'file': str(CLOTH), 'points': int(len(cloth)),
                        'role': 'R7 locked CLOTHING world vertices, used as garment exterior proxy; not body-under-cloth truth'},
        'ops': {'rotateToR7Front': 'x=-y, y=x', 'globalHeightScale': float(s),
                'zOffset': float(zoff), 'extraWidthYScale': y_scale,
                'heightWarp': {'knotsTargetAlignedZ': [[bottom, bottom], [k1, t1], [k2, t2], [top, top]],
                               'betweenKnots': 'continuous piecewise linear with bottom anchor, strictly increasing',
                               'fix': 'bottom anchor replaces earlier discontinuous .069->.060 jump'},
                'zWarpReason': 'template shoulder/wrist boundary provisional centers .305/.069 were mapped to R7 sleeve silhouette approximate .190/.060; R7 likely shortens arms/torso vs realistic template'},
        'oobNote': 'nearestClothingVertexDistance is to a point cloud, not to triangle surface; only a screening metric.',
        'regions': region,
    }
    (E / 'warp-trial.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    np.save(E / 'warp-trial-vertices.npy', w.astype(np.float32))

    # Orthographic inspection overlay: gray garment points behind red wire cage.
    W, H = 1100, 1800
    lo = np.array([-.169, -.4072265625]); hi = np.array([.169, .49593083])

    def px(arr):
        return (np.clip((arr[:, 1] - lo[0]) / (hi[0] - lo[0]) * (W - 1), 0, W - 1).astype(int),
                np.clip((hi[1] - arr[:, 2]) / (hi[1] - lo[1]) * (H - 1), 0, H - 1).astype(int))

    x, y = px(cloth)
    occupied = np.zeros((H, W), np.uint16)
    np.add.at(occupied, (y, x), 1)
    pixels = np.full((H, W, 3), 248, np.uint8)
    pixels[occupied > 0] = 190
    im = Image.fromarray(pixels)
    d = ImageDraw.Draw(im)
    xw, yw = px(w)
    for e in a['edges']:
        d.line([(int(xw[e[0]]), int(yw[e[0]])), (int(xw[e[1]]), int(yw[e[1]]))], fill=(210, 30, 30), width=1)
    im.save(E / 'warp-trial-overlay.png', optimize=True)
    print(json.dumps({'widthYScale': y_scale, 'heightKnots': [[k1, t1], [k2, t2]],
                      'arm': {k: region[k]['nearestClothingVertexDistance_after'] for k in ('upperArm', 'forearm', 'hand')},
                      'report': str(E / 'warp-trial.json')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
