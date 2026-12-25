"""Constrained local ARAP screen on the warped STYLIZED +Y arm.

Inputs: the candidate cage vertices and the geometrically selected R7 sleeve
envelope (target-sleeve.npz).  Boundary vertices shared with torso and hand
are fixed; only the +Y upper-arm/forearm interior moves. Data correspondences
to the sleeve triangle surface are accepted only on a normal-compatible hit.
This is a feasibility screen, not R8-01 acceptance or a production rig.
"""
import argparse
import json
from pathlib import Path
import sys
import time

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from r8_01_arm_project_probe import quant, poly_normals_area, tri_overlaps  # noqa: E402

E = ROOT / 'tests/acceptance/evidence/v9/r8/r8-01/template-probe'
CON = E / 'constrained'


def vertex_normals(v, faces, fn, fa):
    n = np.zeros_like(v)
    for f, normal, area in zip(faces, fn, fa):
        n[list(f)] += normal * area
    return n / np.maximum(np.linalg.norm(n, axis=1), 1e-30)[:, None]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--weights', default='.05,.2,1,5,20,100')
    ap.add_argument('--iterations', type=int, default=40)
    ap.add_argument('--cap', type=float, default=0., help='optional per-vertex correspondence displacement cap')
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    t0 = time.perf_counter()
    a = json.loads((E / 'stylized-female/template-arrays.json').read_text(encoding='utf-8'))
    p_all = np.load(E / 'stylized-warp-trial-vertices.npy').astype(np.float64)
    faces = [tuple(int(i) for i in f['verts']) for f in a['faces']]
    fsets = [int(f['faceSet']) for f in a['faces']]
    sets = {}
    for f in a['faces']:
        sets.setdefault(int(f['faceSet']), set()).update(int(i) for i in f['verts'])
    arm = {i for i in (sets[263] | sets[262]) if p_all[i, 1] > 0}
    boundary = {i for i in arm if i in (sets[260] | sets[273])}
    active = sorted(arm - boundary)
    boundary = sorted(boundary)
    allowed = active + boundary
    m = len(allowed); n_active = len(active)
    local = {g: i for i, g in enumerate(allowed)}
    # Fixed boundary vertices keep warped positions; interior may move.
    free_mask = np.zeros(m, bool); free_mask[:n_active] = True

    sleeve = np.load(CON / 'target-sleeve.npz')
    tv = sleeve['vertices'].astype(np.float64); tt = sleeve['triangles'].astype(np.int32)
    target_tree = BVHTree.FromPolygons([tuple(v) for v in tv], [tuple(int(i) for i in t) for t in tt],
                                       all_triangles=True)
    fn, fa = poly_normals_area(p_all, faces)
    vn = vertex_normals(p_all, faces, fn, fa)

    q = np.full((m, 3), np.nan)
    hit_dist = np.full(m, np.nan)
    hit_dot = np.full(m, np.nan)
    hit_idx = np.full(m, -1, np.int32)
    for li in range(n_active):
        g = active[li]
        hit, normal, f_idx, dist = target_tree.find_nearest(Vector(p_all[g]))
        if hit is None:
            continue
        hit_dist[li] = dist
        hit_dot[li] = float(np.dot(vn[g], np.array(normal)))
        hit_idx[li] = f_idx
        q[li] = np.array(hit)
    accepted = free_mask.copy()
    accepted[:n_active] &= (hit_dist[:n_active] <= .05) & (hit_dot[:n_active] > .10)
    raw_target_distance = np.full(n_active, np.nan)
    raw_target_distance[:] = np.linalg.norm(q[:n_active] - p_all[active], axis=1)
    if args.cap > 0:
        for li in range(n_active):
            vec = q[li] - p_all[active[li]]
            length = float(np.linalg.norm(vec))
            if length > args.cap:
                q[li] = p_all[active[li]] + vec / length * args.cap
    # For nonaccepted active vertices use their current position as a soft anchor
    # only if data weight is nonzero for accepted; do not let missing targets pull.
    print('ARAP inputs', json.dumps({
        'allowed': m, 'active': n_active, 'fixed': len(boundary),
        'hits': int(np.isfinite(hit_dist[:n_active]).sum()),
        'acceptedByDistanceAndNormal': int(accepted.sum()),
        'hitDistP50P95': quant(hit_dist[:n_active]),
        'dotQuantiles': quant(hit_dot[:n_active]),
        'normalPositiveFraction': float((hit_dot[:n_active] > .10).mean())}, ensure_ascii=False), flush=True)

    edges = np.array([(int(e[0]), int(e[1])) for e in a['edges']
                      if int(e[0]) in local and int(e[1]) in local], dtype=np.int32)
    le = np.column_stack((np.array([local[int(g)] for g in edges[:, 0]], dtype=np.int32),
                          np.array([local[int(g)] for g in edges[:, 1]], dtype=np.int32)))
    L = np.zeros((m, m), dtype=np.float64)
    for i, j in le:
        L[i, i] += 1.; L[j, j] += 1.; L[i, j] -= 1.; L[j, i] -= 1.
    neigh = [[] for _ in range(m)]
    for i, j in le:
        neigh[i].append(j); neigh[j].append(i)
    p0 = p_all[allowed].copy()
    # Save coordinates changed in full mesh order for QA.
    def full_from_patch(x):
        w = p_all.copy(); w[allowed] = x; return w

    report = {'phase': 'constrained local ARAP screen; not R8-01 acceptance',
              'sourceTemplate': 'official Body Female - Stylized + continuous height warp',
              'armSet': {'plusArm': len(arm), 'boundaryFixed': len(boundary),
                         'activeInterior': n_active, 'allowedPatched': m},
              'targetSurface': {'file': str(CON / 'target-sleeve.npz'), 'triangles': len(tt), 'vertices': len(tv),
                                'rule': 'geometric +Y sleeve envelope, not semantic skin truth'},
              'correspondences': {'hits': int(np.isfinite(hit_dist[:n_active]).sum()),
                                  'acceptedByDistanceAndNormal': int(accepted.sum()),
                                  'distanceCutoff': .05, 'normalDotCutoff': .10,
                                  'hitDistQuantiles': quant(hit_dist[:n_active]),
                                  'dotQuantiles': quant(hit_dot[:n_active]),
                                  'note': 'normal-opposed or too-far active vertices remain without data term'},
              'edgesWithinPatch': len(le), 'weights': 'uniform neighbor weights; fixed boundary; data term on accepted active only',
              'iterationsMax': args.iterations, 'displacementCap': args.cap,
              'rawTargetDistanceBeforeCapQuantiles': quant(raw_target_distance),
              'runs': [], 'secondsInputs': time.perf_counter() - t0}
    for wd in [float(w) for w in args.weights.split(',')]:
        x = p0.copy()
        R = np.tile(np.eye(3), (m, 1, 1))
        diag = np.diag(np.where(accepted, wd, 0.))
        K = L + diag
        for fi in range(m):
            if not free_mask[fi]:
                K[fi, :] = 0.; K[fi, fi] = 1.
        its = 0
        for it in range(args.iterations):
            rhs = np.zeros((m, 3), dtype=np.float64)
            for i, j in le:
                avg = (R[i] + R[j]) * .5
                d = avg @ (p0[i] - p0[j])
                rhs[i] += d; rhs[j] -= d
            rhs[accepted] += wd * q[accepted]
            rhs[~free_mask] = p0[~free_mask]
            new = np.linalg.solve(K, rhs)
            change = float(np.linalg.norm(new - x))
            x = new
            # local rotations from current x and rest p0
            newR = np.tile(np.eye(3), (m, 1, 1))
            for i in range(m):
                if not neigh[i]:
                    continue
                S = np.zeros((3, 3), dtype=np.float64)
                for j in neigh[i]:
                    S += np.outer(p0[i] - p0[j], x[i] - x[j])
                U, s, Vt = np.linalg.svd(S)
                Rr = Vt.T @ U.T
                if np.linalg.det(Rr) < 0:
                    Vt[-1, :] *= -1
                    Rr = Vt.T @ U.T
                newR[i] = Rr
            R = newR
            its = it + 1
            if change < 1e-9 * max(1., float(np.linalg.norm(x))):
                break
        wf = full_from_patch(x)
        nn, aa = poly_normals_area(wf, faces)
        dot = np.sum(fn * nn, axis=1)
        area_ratio = aa / np.maximum(fa, 1e-30)
        e0 = np.linalg.norm(p0[le[:, 0]] - p0[le[:, 1]], axis=1)
        e1 = np.linalg.norm(x[le[:, 0]] - x[le[:, 1]], axis=1)
        er = e1 / np.maximum(e0, 1e-30)
        forward_after = []
        forward_after_accepted = []
        for li in range(n_active):
            hit, _, _, dist = target_tree.find_nearest(Vector(x[li]))
            if hit is not None:
                forward_after.append(dist)
                if accepted[li]:
                    forward_after_accepted.append(dist)
        # Build full candidate BVH and reverse-screen sleeve vertices; sampled
        # every stride, for height screening only (sleeve exterior vs body cage).
        at = BVHTree.FromPolygons([tuple(p) for p in wf], faces, all_triangles=False)
        stride = max(1, len(tv) // 9000)
        rev = []
        for i in range(0, len(tv), stride):
            hit = at.find_nearest(Vector(tv[i].tolist()))[0]
            if hit is not None:
                rev.append(float((hit - Vector(tv[i].tolist())).length))
        overlaps = tri_overlaps(wf, faces, fsets)
        row = {'dataWeight': wd, 'iterations': its, 'convChange': change,
               'maxDisplacement': float(np.max(np.linalg.norm(x - p0, axis=1))) if m else 0.,
               'meanDisplacementActive': float(np.mean(np.linalg.norm((x - p0)[:n_active], axis=1))),
               'faceFlip': {'dotBelowZero': int((dot < 0).sum()), 'dotBelow0_5': int((dot < .5).sum()),
                            'dotMin': float(dot.min()), 'areaRatioMin': float(area_ratio.min()),
                            'areaBelow0_2': int((area_ratio < .2).sum())},
               'patchEdgeStretch': {'p95': float(np.quantile(er, .95)), 'max': float(er.max()),
                                    'above2': int((er > 2).sum())},
               'forwardActiveToSleeveSurfaceP50P95': [quant(forward_after)['p50'], quant(forward_after)['p95']],
               'forwardAcceptedToSleeveSurfaceP50P95': [quant(forward_after_accepted)['p50'],
                                                         quant(forward_after_accepted)['p95']],
               'reverseSleeveVerticesToCandidateP50P95': [quant(rev)['p50'], quant(rev)['p95']],
               'fractionReverseWithin0_005': float(np.mean(np.asarray(rev) <= .005)),
               'selfOverlapNonAdjacentPairs': overlaps['nonAdjacentOverlapPairs'],
               'selfOverlapByFaceSet': overlaps['byOriginalFaceSetPair'],
               'safeAgainstBaseline': bool((dot < 0).sum() == 0 and overlaps['nonAdjacentOverlapPairs'] <= 372)}
        report['runs'].append(row)
        np.savez_compressed(Path(args.out) / ('candidate-wd-%g.npz' % wd),
                            vertices=wf.astype(np.float32), faces4=np.array(
                                [tuple(f) + (-1,) * (4 - len(f)) for f in faces], dtype=np.int32),
                            faceSet=np.array(fsets, dtype=np.int32))
        print('ARAP_RUN', json.dumps({k: row[k] for k in (
            'dataWeight', 'iterations', 'maxDisplacement', 'faceFlip',
            'patchEdgeStretch', 'forwardActiveToSleeveSurfaceP50P95',
            'forwardAcceptedToSleeveSurfaceP50P95',
            'reverseSleeveVerticesToCandidateP50P95', 'selfOverlapNonAdjacentPairs',
            'safeAgainstBaseline')}, ensure_ascii=False), flush=True)
    report['seconds'] = time.perf_counter() - t0
    (Path(args.out) / 'arap-screen.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print('ARAP_SCREEN', str(Path(args.out) / 'arap-screen.json'), flush=True)


if __name__ == '__main__':
    main()
