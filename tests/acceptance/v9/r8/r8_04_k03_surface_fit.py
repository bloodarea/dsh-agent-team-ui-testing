"""K-03 experiment 2: constrained flatter-surface fit from healthy flank rays.

Use the advisor's second route on the main face component: from each 0.5mm-
spaced cross-section fit a quadratic front-depth curve to offsets outside the
26px mask (|offset|>=28px), then move only the front X of masked vertices
toward that surface. Weight is 1 for distance<=20px and smoothly tapers to 0
at the mask boundary; the closed 235-vertex island is not moved (tested
separately and did not change front depth). UV/topology/material untouched.
Read-only on baseline; only a new work blend is saved if explicitly requested.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from r8_04_ab import (PATHS, ORTHO, RES, X_MIN, CENTER, coordinates, world_coords, pixels,
                      unproject, path_distance, local_geometry, measure, scene_hashes,
                      file_hash, dump)  # noqa: E402
from r8_04_k03_section_probe import sha, stations, EXPECTED_SHA  # noqa: E402

D = HERE.parents[1] / 'evidence/v9/r8/r8-04/k03-diagnosis-v1'
PROF = D / 'section-profiles.npz'
ISLAND = D / 'target-component-global-ids.npy'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--report', required=True)
    ap.add_argument('--save-blend', default='')
    ap.add_argument('--radius', type=float, default=26.)
    ap.add_argument('--full-weight-inside', type=float, default=20.)
    ap.add_argument('--max-delta-mm', type=float, default=3.0)
    ap.add_argument('--ids-sha', default='')
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    t0 = time.perf_counter()
    src = Path(bpy.data.filepath)
    if sha(src) != EXPECTED_SHA:
        raise RuntimeError('unexpected baseline SHA')
    obj = bpy.data.objects['SKIN']; me = obj.data
    before = coordinates(me)
    world = world_coords(obj, before); xy = pixels(world)
    candidate = (world[:, 0] > X_MIN) & (xy[:, 0] > 150) & (xy[:, 0] < 865) & (xy[:, 1] > 515) & (xy[:, 1] < 735)
    d = path_distance(xy)
    mask = candidate & (d <= args.radius)
    geo = local_geometry(obj, before, mask)
    base_metric, base_pairs, base_contact = measure(obj, before, geo)
    hashes_before = scene_hashes()
    print('BASELINE', json.dumps(base_metric), flush=True)

    profile = np.load(PROF); offsets = profile['offsets'].astype(np.float64)
    island = set(np.load(ISLAND).astype(int).tolist())
    target = np.flatnonzero(mask)
    # exclude the separate island; it did not affect front ray depth and is
    # closed, so flattening it would be unverified harm without benefit.
    target_no_island = np.array([i for i in target if int(i) not in island], dtype=int)
    station_data = []
    for pi, path in enumerate(PATHS):
        sts = stations(path, .5)
        prof = profile['path%d' % pi].astype(np.float64) * 1000.
        coefs = []
        for row in prof:
            fitm = (np.abs(offsets) >= 28) & np.isfinite(row)
            coefs.append(np.polyfit(offsets[fitm], row[fitm], 2))
        coefs = np.array(coefs)
        if len(sts) != len(prof):
            raise RuntimeError('station count mismatch')
        station_data.append({'points': np.array([p for p, n in sts]),
                             'normals': np.array([n for p, n in sts]),
                             'coefs': coefs})
    # For each target vertex pick its nearest path station, signed offset along
    # that station's cross-section normal, then evaluate fitted front depth.
    pts_xy = xy[target_no_island].astype(np.float64)
    best_dist = np.full(len(target_no_island), np.inf); best_pi = np.zeros(len(target_no_island), int)
    best_si = np.zeros(len(target_no_island), int); best_off = np.zeros(len(target_no_island))
    for pi, sd in enumerate(station_data):
        diff = pts_xy[:, None, :] - sd['points'][None, :, :]
        dist2 = np.sum(diff * diff, axis=2)
        si = np.argmin(dist2, axis=1); idx = np.arange(len(pts_xy))
        mind = np.sqrt(dist2[idx, si])
        off = np.sum((pts_xy - sd['points'][si]) * sd['normals'][si], axis=1)
        better = mind < best_dist
        best_dist[better] = mind[better]; best_pi[better] = pi; best_si[better] = si[better]; best_off[better] = off[better]
    fit_x_mm = np.array([station_data[best_pi[k]]['coefs'][best_si[k]] @ np.array(
        [best_off[k]**2, best_off[k], 1.0]) for k in range(len(target_no_island))])
    current_x_mm = world[target_no_island, 0] * 1000.
    raw_delta_mm = fit_x_mm - current_x_mm
    w = np.clip((args.radius - d[target_no_island]) / max(args.radius - args.full_weight_inside, 1e-9), 0, 1)
    w = w * w * (3 - 2 * w)
    clipped_delta = np.clip(raw_delta_mm, -args.max_delta_mm, args.max_delta_mm)
    dx_mm = clipped_delta * w
    after = before.copy()
    after[target_no_island, 0] += dx_mm.astype(np.float32) / 1000.
    # Apply only x, using setter for speed and to preserve every other field.
    me.vertices.foreach_set('co', after.ravel()); me.update(); bpy.context.view_layer.update()
    metric, pairs, contact = measure(obj, after, geo)
    hashes_after = scene_hashes()
    d3 = np.linalg.norm(after - before, axis=1) * 1000.
    print('AFTER', json.dumps(metric), flush=True)
    report = {
        'phase': 'K-03 constrained front-X flattener from robust healthy-flank quadratic; experiment only',
        'source': str(src), 'sourceSha256': sha(src),
        'method': 'per path-station quadratic fit on |offset|>=28px from 0.5mm sections; move masked main-face vertices along world X to fit; alpha=full inside20px smoothstep to0 at26px',
        'radiusPx': args.radius, 'fullWeightInsidePx': args.full_weight_inside,
        'maxDeltaCapMm': args.max_delta_mm, 'clippedDeltaVertices': int((np.abs(raw_delta_mm)>args.max_delta_mm).sum()),
        'targetVertices': int(mask.sum()), 'targetMainExcludingClosedIsland': len(target_no_island),
        'excludedIslandVertices': len(island), 'maskIdsSha256': hashlib.sha256(mask.nonzero()[0].astype(np.int32).tobytes()).hexdigest(),
        'fittedDeltaRawMm': {'quantiles': np.quantile(raw_delta_mm,[0,.25,.5,.75,.9,.95,.99,1]).tolist()},
        'appliedDeltaMm': {'quantiles': np.quantile(dx_mm,[0,.25,.5,.75,.9,.95,.99,1]).tolist(),
                           'minMax': [float(dx_mm.min()),float(dx_mm.max())]},
        'targetChangedVertices': int((d3>1e-5).sum()),
        'protectedChangedVerticesExact': int((np.any(after[~mask] != before[~mask], axis=1)).sum()),
        'protectedMaxDisplacementMm': float(d3[~mask].max()),
        'targetMaxDisplacementMm': float(d3[mask].max()),
        'baselineMetric': base_metric, 'afterMetric': metric,
        'newOverlapPairs': len(pairs-base_pairs), 'removedOverlapPairs': len(base_pairs-pairs),
        'newGlassesSkinOverlapPairs': len(contact-base_contact), 'removedGlassesSkinOverlapPairs': len(base_contact-contact),
        'hashesBefore': hashes_before, 'hashesAfter': hashes_after,
        'hashPreservation': {'otherObjectsUnchanged': {k:(hashes_before[k]==hashes_after[k]) for k in hashes_before if k!='SKIN'},
            'skinTopologyUnchanged': hashes_before['SKIN']['topologySha256']==hashes_after['SKIN']['topologySha256'],
            'skinUVUnchanged': hashes_before['SKIN']['uvSha256']==hashes_after['SKIN']['uvSha256'],
            'skinMaterialsUnchanged': hashes_before['SKIN']['materialsSha256']==hashes_after['SKIN']['materialsSha256']},
        'seconds': time.perf_counter()-t0}
    Path(args.report).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    if args.save_blend:
        Path(args.save_blend).parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=args.save_blend, compress=True)
        report['savedBlend']=args.save_blend; report['savedBlendSha256']=file_hash(args.save_blend)
        Path(args.report).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
        print('SAVED',args.save_blend,report['savedBlendSha256'],flush=True)


if __name__ == '__main__':
    main()
