"""Exploratory non-rigid alignment of the CC0 STYLIZED base cage to R7 clothing.

Screen only; no template pass, projection or acceptance. The face-set arm
labels were found from the actual stylized wire cage: upper arm 263, forearm
262, hand 273; 260 is the shoulder band and 259 the torso.
"""
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[4]
E = ROOT / 'tests/acceptance/evidence/v9/r8/r8-01/template-probe'
ARRAYS = E / 'stylized-female/template-arrays.json'
CLOTH = E / 'target/target-clothing-world.npy'


def quant(d):
    return {k: float(v) for k, v in zip(('p00', 'p25', 'p50', 'p75', 'p90', 'p95', 'p99', 'max'),
                                         np.quantile(d, [0, .25, .5, .75, .9, .95, .99, 1]))}


def main():
    a = json.loads(ARRAYS.read_text(encoding='utf-8'))
    raw = np.array(a['vertices'], dtype=np.float64)
    raw[:, 0] -= (raw[:, 0].min() + raw[:, 0].max()) / 2
    raw[:, 1] -= (raw[:, 1].min() + raw[:, 1].max()) / 2
    skin = np.load(E / 'target/target-skin-world.npy').astype(np.float64)
    top = float(skin[:, 2].max())
    bottom = float(skin[:, 2].min())
    s = (top - bottom) / (raw[:, 2].max() - raw[:, 2].min())
    base = np.column_stack((-raw[:, 1], raw[:, 0], raw[:, 2])) * s
    base[:, 2] += bottom - raw[:, 2].min() * s
    cloth = np.load(CLOTH).astype(np.float64)
    tree = cKDTree(cloth)
    d0, _ = tree.query(base, k=1)

    y_scale = .74
    w = base.copy()
    w[:, 1] *= y_scale
    z = w[:, 2]
    k1, k2, t1, t2 = .090, .263, .060, .190
    out = z.copy()
    bottom = float(base[:, 2].min())
    low = z < k1
    out[low] = bottom + (z[low] - bottom) / (k1 - bottom) * (t1 - bottom)
    mid = (z >= k1) & (z < k2)
    out[mid] = t1 + (z[mid] - k1) / (k2 - k1) * (t2 - t1)
    high = z >= k2
    out[high] = t2 + (z[high] - k2) / (base[:, 2].max() - k2) * (top - t2)
    w[:, 2] = out
    d1, near = tree.query(w, k=1)
    sets = defaultdict(set)
    for f in a['faces']:
        sets[int(f['faceSet'])].update(int(i) for i in f['verts'])
    labels = {263: 'upperArm', 262: 'forearm', 273: 'hand', 260: 'shoulderBand', 259: 'torso'}
    regions = {}
    for sid, name in labels.items():
        ix = np.array(sorted(sets[sid]))
        regions[name] = {'faceSet': sid, 'vertices': len(ix),
                         'nearestClothingVertexDistance_before': quant(d0[ix]),
                         'nearestClothingVertexDistance_after': quant(d1[ix])}
    report = {'phase': 'exploratory global alignment only; not projected/fitted and not R8-01 acceptance',
              'sourceTemplate': {'file': 'Blender official Human Base Meshes v1.4.1',
                                 'collection': 'Body Female - Stylized', 'object': 'GEO-body_female_stylized'},
              'targetCloud': {'file': str(CLOTH), 'points': len(cloth), 'role': 'R7 CLOTHING world point cloud as exterior screening proxy'},
              'ops': {'rotateToR7Front': 'x=-y, y=x', 'globalHeightScale': float(s),
                      'zOffset': float(bottom - raw[:, 2].min() * s), 'extraWidthYScale': y_scale,
                      'heightWarp': {'knotsTargetAlignedZ': [[bottom, bottom], [k1, t1], [k2, t2], [top, top]],
                                     'betweenKnots': 'continuous piecewise linear with bottom anchor, strictly increasing',
                                     'fix': 'bottom anchor replaces earlier discontinuous .090->.060 jump'},
                      'warpReason': 'stylized template shoulder/wrist boundary provisional centers .263/.090 mapped to R7 sleeve silhouette approximate .190/.060'},
              'regions': regions,
              'note': 'nearestClothingVertexDistance is to vertex cloud, not triangle surface; screening only; no projection/flips/deformation/coverage acceptance'}
    (E / 'stylized-warp-trial.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    np.save(E / 'stylized-warp-trial-vertices.npy', w.astype(np.float32))

    W, H = 1100, 1800
    lo = np.array([-.169, bottom]); hi = np.array([.169, top])

    def px(arr):
        return (np.clip((arr[:, 1] - lo[0]) / (hi[0] - lo[0]) * (W - 1), 0, W - 1).astype(int),
                np.clip((hi[1] - arr[:, 2]) / (hi[1] - lo[1]) * (H - 1), 0, H - 1).astype(int))
    x, y = px(cloth)
    occ = np.zeros((H, W), np.uint16)
    np.add.at(occ, (y, x), 1)
    pixels = np.full((H, W, 3), 248, np.uint8)
    pixels[occ > 0] = 190
    im = Image.fromarray(pixels)
    d = ImageDraw.Draw(im)
    xw, yw = px(w)
    for e in a['edges']:
        d.line([(int(xw[e[0]]), int(yw[e[0]])), (int(xw[e[1]]), int(yw[e[1]]))], fill=(210, 30, 30), width=1)
    im.save(E / 'stylized-warp-trial-overlay.png', optimize=True)
    print(json.dumps({'widthYScale': y_scale, 'heightKnots': [[k1, t1], [k2, t2]],
                      'arm': {k: {'beforeP50P95': [regions[k]['nearestClothingVertexDistance_before']['p50'],
                                                     regions[k]['nearestClothingVertexDistance_before']['p95']],
                                  'afterP50P95': [regions[k]['nearestClothingVertexDistance_after']['p50'],
                                                  regions[k]['nearestClothingVertexDistance_after']['p95']]}
                              for k in ('upperArm', 'forearm', 'hand')}}, ensure_ascii=False))


if __name__ == '__main__':
    main()
