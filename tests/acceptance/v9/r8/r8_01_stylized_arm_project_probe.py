"""Exploratory hard projection of the warped STYLIZED template arm to R7 cloth.

Same read-only/screening semantics as the realistic arm trial. Stylized arm
face sets: upper 263, forearm 262, hand 273; torso 259. Not R8-01 acceptance.
"""
import argparse
import hashlib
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
EXPECTED = '22166252a47dd2684ea036360c2153a7f310d2932c9254400d4862af0770eb51'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    t0 = time.perf_counter()
    with Path(bpy.data.filepath).open('rb') as stream:
        sha = hashlib.file_digest(stream, 'sha256').hexdigest()
    if sha != EXPECTED:
        raise RuntimeError('Unexpected R7 working copy SHA ' + sha)
    a = json.loads((E / 'stylized-female/template-arrays.json').read_text(encoding='utf-8'))
    base = np.load(E / 'stylized-warp-trial-vertices.npy').astype(np.float64)
    faces = [tuple(int(i) for i in f['verts']) for f in a['faces']]
    face_sets = [int(f['faceSet']) for f in a['faces']]
    sets = {}
    for f in a['faces']:
        sets.setdefault(int(f['faceSet']), set()).update(int(i) for i in f['verts'])
    arm = sorted(sets[263] | sets[262])
    obj = bpy.data.objects['CLOTHING']
    tree = BVHTree.FromObject(obj, bpy.context.evaluated_depsgraph_get())
    mat = np.array(obj.matrix_world, dtype=np.float64)
    inv = np.array(obj.matrix_world.inverted(), dtype=np.float64)
    projected = base.copy()
    disp = []
    misses = 0
    for i in arm:
        loc = inv[:3, :3] @ base[i] + inv[:3, 3]
        hit, _, _, _ = tree.find_nearest(Vector(loc))
        if hit is None:
            misses += 1
            continue
        world = mat[:3, :3] @ np.array(hit, dtype=np.float64) + mat[:3, 3]
        projected[i] = world
        disp.append(float(np.linalg.norm(projected[i] - base[i])))
    n0, ar0 = poly_normals_area(base, faces)
    n1, ar1 = poly_normals_area(projected, faces)
    dot = np.sum(n0 * n1, axis=1)
    ratio_area = ar1 / np.maximum(ar0, 1e-30)
    edges = np.array(a['edges'], dtype=int)
    e0 = np.linalg.norm(base[edges[:, 0]] - base[edges[:, 1]], axis=1)
    e1 = np.linalg.norm(projected[edges[:, 0]] - projected[edges[:, 1]], axis=1)
    er = e1 / np.maximum(e0, 1e-30)
    arm_edge = np.array([bool(set(edges[k]) & set(arm)) for k in range(len(edges))])
    before_self = tri_overlaps(base, faces, face_sets)
    after_self = tri_overlaps(projected, faces, face_sets)
    locall = np.empty(len(obj.data.vertices) * 3, dtype=np.float32)
    obj.data.vertices.foreach_get('co', locall)
    loc = locall.reshape(-1, 3).astype(np.float64)
    world_v = loc @ mat[:3, :3].T + mat[:3, 3]
    m = (world_v[:, 1] > .060) & (world_v[:, 2] > .052) & (world_v[:, 2] < .210) & (world_v[:, 0] < .060)
    inds = np.nonzero(m)[0]
    stride = max(1, len(inds) // 16000)
    sample = inds[::stride]
    bt = BVHTree.FromPolygons([tuple(p) for p in base], faces, all_triangles=False)
    at = BVHTree.FromPolygons([tuple(p) for p in projected], faces, all_triangles=False)
    rev_before, rev_after = [], []
    for i in sample:
        p = Vector(world_v[i].tolist())
        h0 = bt.find_nearest(p)[0]
        h1 = at.find_nearest(p)[0]
        if h0 is not None:
            rev_before.append(float((h0 - p).length))
        if h1 is not None:
            rev_after.append(float((h1 - p).length))
    report = {
        'phase': 'exploratory hard projection of warped STYLIZED template arm only; not R8-01 acceptance',
        'source': bpy.data.filepath, 'sourceSha256': sha,
        'armFaceSetsProjected': [263, 262], 'projectedVertices': len(arm), 'misses': misses,
        'projectionDisplacement': quant(disp),
        'faceFlip': {'faces': len(faces), 'normalDotBelowZero': int((dot < 0).sum()),
                     'normalDotBelow0_5': int((dot < .5).sum()), 'normalDotQuantiles': quant(dot),
                     'areaRatioQuantiles': quant(ratio_area), 'areaRatioBelow0_2': int((ratio_area < .2).sum())},
        'edgeStretch': {'all': quant(er), 'allAbove2': int((er > 2).sum()),
                        'edgesTouchingProjectedArm': int(arm_edge.sum()),
                        'armEdgeRatio': quant(er[arm_edge]), 'armAbove2': int((er[arm_edge] > 2).sum())},
        'selfOverlapAllTemplateTriangles': {'before': before_self, 'after': after_self},
        'reverseUnsafeBoxScreen': {'clothVerticesInBox': int(len(inds)), 'sampled': len(rev_before), 'stride': stride,
                                   'before': quant(rev_before), 'after': quant(rev_after),
                                   'fractionAfterWithin0_005': float(np.mean(np.asarray(rev_after) <= .005))},
        'limits': ['target CLOTHING is exterior, not skin; unsafe box mixes torso/flank',
                   'naive nearest projection is not local ARAP; no arm-diameter threshold/deformation test',
                   'self-overlap counts are BVH triangle pairs excluding shared vertex; tolerance sensitive',
                   'does not alter R8-01 fail or R9 block'], 'seconds': time.perf_counter() - t0}
    out = Path(args.out)
    faces4 = np.full((len(faces), 4), -1, dtype=np.int32)
    for i, f in enumerate(faces):
        faces4[i, :len(f)] = f
    np.savez_compressed(out / 'stylized-arm-projection-trial1.npz', vertices=projected.astype(np.float32),
                        faces4=faces4, faceSet=np.array(face_sets, dtype=np.int32),
                        projectedArmIndex=np.array(arm, dtype=np.int32))
    (out / 'stylized-arm-projection-trial1.json').write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print('STYLIZED_ARM_PROJECT', json.dumps({
        'projected': len(arm), 'misses': misses,
        'flipDotBelowZero': report['faceFlip']['normalDotBelowZero'],
        'flipDotBelow0_5': report['faceFlip']['normalDotBelow0_5'],
        'minDot': float(dot.min()), 'areaRatio<0.2': report['faceFlip']['areaRatioBelow0_2'],
        'selfBefore': before_self['nonAdjacentOverlapPairs'], 'selfAfter': after_self['nonAdjacentOverlapPairs'],
        'revBeforeP50P95': [quant(rev_before)['p50'], quant(rev_before)['p95']],
        'revAfterP50P95': [quant(rev_after)['p50'], quant(rev_after)['p95']]}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
