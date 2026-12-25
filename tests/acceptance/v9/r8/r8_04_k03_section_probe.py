"""K-03 diagnostic: 0.5mm-spaced orthogonal sections through the hidden rims.

Advisor-recommended first step. Read-only on the locked R7 realistic parts copy.
For each station on the previously registered lower-rim paths, cast a fan of
-X rays across the rim and record every hit (front depth, normal) plus whether
multiple front layers exist. This is diagnosis, not a repair/acceptance.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from r8_04_ab import PATHS, CENTER, ORTHO, RES, X_MIN  # noqa: E402

EXPECTED_SHA = '22166252a47dd2684ea036360c2153a7f310d2932c9254400d4862af0770eb51'


def pixels(world):
    return np.column_stack(((world[:,1]-CENTER[1])*RES/ORTHO+RES/2,
                            (CENTER[2]-world[:,2])*RES/ORTHO+RES/2))


def unproject(pixel, x):
    return Vector((x, CENTER[1]+(pixel[0]-RES/2)*ORTHO/RES,
                   CENTER[2]-(pixel[1]-RES/2)*ORTHO/RES))


def sha(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def quant(a):
    a = np.asarray(a, dtype=float)
    a = a[np.isfinite(a)]
    if not len(a):
        return None
    return {k: float(v) for k, v in zip(('p00','p25','p50','p75','p90','p95','p99','max'),
                                         np.quantile(a, [0,.25,.5,.75,.9,.95,.99,1]))}


def stations(path, step_m):
    # resample polyline at a fixed world distance
    segs = []
    total = 0.0
    for p, q in zip(path[:-1], path[1:]):
        d = float(np.linalg.norm(q-p))
        segs.append((p, q, total, d)); total += d * ORTHO / RES
    out = []
    target = 0.0
    while target < total:
        for p, q, start, d in segs:
            end = start + d * ORTHO / RES
            if target <= end + 1e-12:
                len_px = max(d, 1e-12)
                t = (target - start) / (end - start) if end > start else 0.0
                pt = p + t * (q-p)
                v = (q-p) / len_px
                n = np.array([-v[1], v[0]], float)
                out.append((pt.astype(float), n))
                break
        target += step_m * .001
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--expected-sha', default=EXPECTED_SHA)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    src = Path(bpy.data.filepath)
    if sha(src) != args.expected_sha:
        raise RuntimeError('Unexpected locked R7 working copy SHA ' + sha(src))
    obj = bpy.data.objects['SKIN']; me = obj.data
    co = np.empty(len(me.vertices)*3, np.float32); me.vertices.foreach_get('co', co)
    co = co.reshape(-1,3)
    mw = np.array(obj.matrix_world, dtype=np.float64)
    world = co.astype(np.float64) @ mw[:3,:3].T + mw[:3,3]
    loops = np.empty(len(me.loops), np.int32); me.loops.foreach_get('vertex_index', loops)
    tri = loops.reshape(-1,3)
    xy_all = pixels(world)
    local_v = (world[:,0] > X_MIN-.005) & (xy_all[:,0] > 130) & (xy_all[:,0] < 890) & (xy_all[:,1] > 500) & (xy_all[:,1] < 760)
    face_ids = np.flatnonzero(local_v[tri].any(axis=1))
    t = tri[face_ids]
    used, inv = np.unique(t.ravel(), return_inverse=True)
    local_t = inv.reshape(-1,3).astype(np.int32)
    tree = BVHTree.FromPolygons(world[used].tolist(), local_t.tolist(), all_triangles=True, epsilon=0.0)
    offsets = np.arange(-50., 50.0001, 1.0)
    all_rows = []
    hitcounts = []
    center_hits = []
    floors = []
    for pi, path in enumerate(PATHS):
        sts = stations(path, .5)
        profiles = np.full((len(sts), len(offsets)), np.nan, dtype=np.float32)
        nrmx = np.full_like(profiles, np.nan)
        for si, (pt, normal) in enumerate(sts):
            for oi, off in enumerate(offsets):
                pix = pt + off * normal
                origin = unproject(pix, .12)
                direction = Vector((-1,0,0))
                hits = []
                rem = .11
                start = origin.copy()
                for _ in range(16):
                    loc, hitn, fidx, dist = tree.ray_cast(start, direction, rem)
                    if loc is None:
                        break
                    hits.append({'x': float(loc.x), 'y': float(loc.y), 'z': float(loc.z),
                                 'normal': [float(v) for v in hitn], 'localFace': int(fidx),
                                 'sourceFace': int(face_ids[fidx])})
                    if len(hits) >= 16:
                        break
                    rem -= float(dist) + .00015
                    if rem <= 0:
                        break
                    start = loc + direction * .00015
                hitcounts.append(len(hits))
                if hits:
                    h = max(hits, key=lambda hh: hh['x'])
                    profiles[si, oi] = h['x']
                    nrmx[si, oi] = float(h['normal'][0])
                if abs(off) < 1e-9:
                    center_hits.append(hits)
            # consecutive stations: summarize
        at = np.arange(len(offsets))
        center_i = 50
        flank_l = profiles[:, 10]   # -40 px
        flank_r = profiles[:, 90]   # +40 px
        flank_mean = (flank_l + flank_r) / 2
        groove = 1000 * (flank_mean - profiles[:, center_i])
        # find deepest first-surface point within +/-26px of registered center
        sub = profiles[:, center_i-26:center_i+27]
        deepest_i = np.nanargmin(sub, axis=1) + center_i - 26
        deepest_off = offsets[deepest_i]
        deepest_groove = 1000 * (flank_mean - sub[np.arange(len(sub)), np.nanargmin(sub, axis=1)])
        all_rows.append({'path': pi, 'stations': len(sts), 'at0_centerProfiles': profiles[:, center_i].tolist(),
                         'profileMatrix': profiles.tolist(),
                         'deepestOffsetPx': deepest_off.tolist(),
                         'deepestGrooveMm': deepest_groove.tolist(),
                         'centeredGrooveMm': groove.tolist()})
        floors.extend(profiles.reshape(-1).tolist())
    # Center-line hit-layer statistics; top1-top2 gap near front.
    gaps = []; center_nhits = []
    for h in center_hits:
        hs = sorted([x['x'] for x in h], reverse=True)
        center_nhits.append(len(hs))
        if len(hs)>1:
            gaps.append(1000*(hs[0]-hs[1]))
    # stats over all rays: number of hits and near-front extra layer gaps
    near_gaps = []
    # recomputing all ray hit lists would cost another pass; center lines give
    # the null control, all-ray distribution is in hitcounts only.
    report = {
        'phase': 'K-03 raster/section diagnostic only; no mesh modification and no repair claim',
        'source': str(src), 'sourceSha256': sha(src), 'blender': bpy.app.version_string,
        'skinTriangles': int(len(tri)), 'localVertices': int(len(used)), 'localFaces': int(len(local_t)),
        'paths': [p.tolist() for p in PATHS], 'orthoScale': ORTHO, 'res1024': RES,
        'centerWorldX': CENTER[0], 'rayStartX': .12, 'rayDirection': [-1,0,0],
        'sectionStepMm': .5, 'offsetPx': [float(offsets[0]), float(offsets[-1]), 1.0],
        'rows': [{k:v for k,v in r.items() if k!='profileMatrix'} for r in all_rows],
        'allRaysHitCountHistogram': {str(k): int(v) for k,v in zip(*np.unique(hitcounts, return_counts=True))},
        'centerHitsTotal': len(center_hits), 'centerHitCountHistogram': {str(k): int(v) for k,v in zip(*np.unique(center_nhits, return_counts=True))},
        'centerTopTwoHitGapMm': quant(gaps),
        'ranges': {'frontDepthAllRaysMm': quant(np.array(floors)*1000)},
        'interpretationLimits': ['R8-04 paths are image-registered, not exact anatomical rim curves',
            'front ray depth on a triangulated skin may mix surface waviness and shading; check normal/color maps',
            'multiple ray hits can be legitimate closed head/back layers, not automatically a fold/cap',
            'no claim yet of shallow groove only or folded wall'],
    }
    (out / 'section-probe.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    np.savez_compressed(out / 'section-profiles.npz', offsets=offsets, path0=np.array(all_rows[0]['profileMatrix']),
                        path1=np.array(all_rows[1]['profileMatrix']))
    print('K03_SECTION', json.dumps({'rows': [(r['stations'], quant(r['centeredGrooveMm']), quant(r['deepestGrooveMm'])) for r in all_rows],
          'hitcounts': report['allRaysHitCountHistogram'], 'centerGap': report['centerTopTwoHitGapMm']}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
