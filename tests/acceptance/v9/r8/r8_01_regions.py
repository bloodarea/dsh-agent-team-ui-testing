"""Quantitative local inspection of the actual full-part candidates.

ROI ranges are approximate anatomy windows in the measured R7 world bounds.
No anatomy ring is inferred solely from an edge graph or face count.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from r8_01_visuals import load, visual


def subset(mesh, mask):
    counts = mesh['counts'][mask]
    starts = mesh['starts'][mask]
    loops = np.concatenate([mesh['loops'][s:s+c] for s, c in zip(starts, counts)])
    verts = np.unique(loops)
    remap = np.full(len(mesh['vertices']), -1, np.int32)
    remap[verts] = np.arange(len(verts), dtype=np.int32)
    edges = mesh['edges']
    keep = (remap[edges] >= 0).all(axis=1)
    valence = np.bincount(edges.reshape(-1), minlength=len(remap))
    return {'vertices': mesh['vertices'][verts], 'loops': remap[loops], 'counts': counts,
            'starts': np.r_[0, np.cumsum(counts[:-1])].astype(np.int32),
            'edges': remap[edges[keep]], 'full_valence': valence[verts]}


def roi(mesh, mask, name, out):
    if not mask.any():
        return {'status': 'uncovered', 'reason': 'No candidate face centroid in approximate ROI'}
    part = subset(mesh, mask)
    counts = part['counts']
    valence = part['full_valence']
    ratio = float((counts == 4).sum()/len(counts))
    hist = {str(i): int(n) for i, n in enumerate(np.bincount(valence)) if n}
    visual(out / f'{name}_wire.png', name, 'wire', part, part)
    visual(out / f'{name}_heat.png', name, 'heat', part, part)
    return {'status': 'inspected-unqualified', 'faceCount': len(counts), 'vertexCount': len(valence),
            'quadRatio': ratio, 'triangles': int((counts == 3).sum()), 'ngons': int((counts > 4).sum()),
            'fullMeshValenceHistogram': hist, 'nonFourValenceVertices': int((valence != 4).sum()),
            'valenceAbove5': int((valence > 5).sum()),
            'reason': 'Geometric ROI inspected; anatomical loop continuity and joint transition not independently authored/verified.'}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    source = json.loads((args.directory / 'SKIN.json').read_text(encoding='utf-8'))
    inv = json.loads((args.directory / 'inventory.json').read_text(encoding='utf-8'))
    bounds = np.array([source['source']['boundsMinWorld'], source['source']['boundsMaxWorld']])
    span = bounds[1]-bounds[0]
    eye_centers = [np.array(obj['matrixWorld'])[:3, 3] for obj in inv['objects'] if obj['name'] in {'EYE_L', 'EYE_R'}]
    eye_z = float(np.mean([p[2] for p in eye_centers]))
    eye_frac = (eye_z-bounds[0, 2])/span[2]
    region_names = ('eye', 'mouth', 'neck-shoulder', 'armpit-L', 'armpit-R', 'elbow-L', 'elbow-R', 'knee-L', 'knee-R')
    region_results = {name: {'status': 'uncovered', 'reason': 'No final measured skin candidate'} for name in region_names}
    if (args.directory / 'SKIN_low.npz').exists():
        skin = load(args.directory / 'SKIN_low.npz')
        v = skin['vertices']
        centers = np.add.reduceat(v[skin['loops']], skin['starts'], axis=0)/skin['counts'][:, None]
        x, y, z = ((centers-bounds[0])/span).T
        center_y = y-0.5
        regions = {
            'eye': (x > 0.67) & (abs(center_y) < 0.17) & (z > eye_frac-0.025) & (z < eye_frac+0.035),
            'mouth': (x > 0.67) & (abs(center_y) < 0.12) & (z > eye_frac-0.075) & (z <= eye_frac-0.025),
            'neck-shoulder': (abs(center_y) < 0.36) & (z > 0.76) & (z < 0.86),
            'armpit-L': (center_y > 0.13) & (center_y < 0.33) & (z > 0.67) & (z < 0.78),
            'armpit-R': (center_y < -0.13) & (center_y > -0.33) & (z > 0.67) & (z < 0.78),
            'elbow-L': (center_y > 0.26) & (z > 0.52) & (z < 0.66),
            'elbow-R': (center_y < -0.26) & (z > 0.52) & (z < 0.66),
            'knee-L': (center_y > 0) & (z > 0.20) & (z < 0.34),
            'knee-R': (center_y < 0) & (z > 0.20) & (z < 0.34),
        }
        region_results = {name: roi(skin, mask, name, args.out) for name, mask in regions.items()}
    report = {'asset': source['asset'], 'sourceSha256': source['sourceSha256'], 'skinBoundsWorld': bounds.tolist(),
              'eyeCenterZWorld': eye_z, 'eyeCenterHeightFraction': eye_frac,
              'regionBasis': 'Face-centroid windows in source skin bounds; approximate anatomical locations from R7 front images. '
                             'L/R denote positive/negative world Y for these front-axis +X assets; full topology valence used.',
              'regions': region_results}
    clothing_file = args.directory / 'CLOTHING_low.npz'
    if clothing_file.exists():
        clothing = load(clothing_file)
        clothing_report = json.loads((args.directory / 'CLOTHING.json').read_text(encoding='utf-8'))
        # Boundary-edge face incidence from the actual low mesh.
        edges = clothing['edges']
        face_edges = {}
        for i, (s, n) in enumerate(zip(clothing['starts'], clothing['counts'])):
            f = clothing['loops'][s:s+n]
            for a, b in zip(f, np.roll(f, -1)):
                face_edges.setdefault(tuple(sorted((int(a), int(b)))), []).append(i)
        ids = {v[0] for v in face_edges.values() if len(v) == 1}
        mask = np.zeros(len(clothing['counts']), bool)
        if ids:
            mask[list(ids)] = True
        report['regions']['clothing-boundary'] = roi(clothing, mask, 'clothing-boundary', args.out)
        report['regions']['clothing-boundary']['globalBoundaryEdges'] = clothing_report['afterProjection']['boundaryEdges']
    (args.out / 'regions.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
