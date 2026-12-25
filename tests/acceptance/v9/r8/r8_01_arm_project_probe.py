"""Exploratory hard-projection of the warped CC0 upper arm/forearm to R7 cloth.

Read-only against the opened locked R7 working copy. No R7 data is saved; this
is a probe candidate, not an R8-01 pass. It snapshots template vertices to the
nearest CLOTHING triangle; it makes no claim of ARAP, coverage or animation
quality. Raw JSON/arrays are saved only when requested by the caller.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import sys
import time

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
E = ROOT / 'tests/acceptance/evidence/v9/r8/r8-01/template-probe'
EXPECTED = '22166252a47dd2684ea036360c2153a7f310d2932c9254400d4862af0770eb51'


def quant(a):
    return {k: float(v) for k, v in zip(('p00', 'p25', 'p50', 'p75', 'p90', 'p95', 'p99', 'max'),
                                         np.quantile(np.asarray(a, dtype=float), [0, .25, .5, .75, .9, .95, .99, 1]))}


def poly_normals_area(verts, faces):
    n = len(faces)
    normal = np.zeros((n, 3), dtype=np.float64)
    for i, f in enumerate(faces):
        p = verts[list(f)]
        # Newell vector works for both the triangles and quads in this cage.
        roll = np.roll(p, -1, axis=0)
        normal[i] = np.cross(p, roll).sum(axis=0)
    area = np.linalg.norm(normal, axis=1) * .5
    normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-30)[:, None]
    return normal, area


def tri_overlaps(verts, faces, face_sets, return_pairs=False):
    """Count non-adjacent triangle intersections by BVH self-query."""
    bm = bmesh.new()
    try:
        for p in verts:
            bm.verts.new(tuple(p))
        bm.verts.ensure_lookup_table()
        for f in faces:
            bm.faces.new([bm.verts[i] for i in f])
        bmesh.ops.triangulate(bm, faces=list(bm.faces))
        tris = [tuple(v.index for v in f.verts) for f in bm.faces]
    finally:
        bm.free()
    tree = BVHTree.FromPolygons([tuple(p) for p in verts], tris, all_triangles=True)
    pairs = tree.overlap(tree)
    nonadj = []
    for i, j in pairs:
        if i >= j:
            continue
        if set(tris[i]) & set(tris[j]):
            continue
        nonadj.append((i, j))
    # Associate each triangulated face with the original quad's face set.
    vertex_faces = defaultdict(list)
    for k, f in enumerate(faces):
        for v in f:
            vertex_faces[v].append(k)
    tri_fs = []
    for tri in tris:
        candidates = set(vertex_faces[tri[0]])
        for v in tri[1:]:
            candidates &= set(vertex_faces[v])
        kinds = [face_sets[k] for k in candidates if set(tri).issubset(faces[k])]
        tri_fs.append(int(kinds[0]) if kinds else -1)
    by_set = {}
    bounds = None
    centers = None
    if nonadj:
        centers = np.array([np.mean([verts[i] for i in tris[k]], axis=0)
                            for k in range(len(tris))])
        used = sorted({k for pair in nonadj for k in pair})
        points = centers[used]
        bounds = {'min': points.min(0).tolist(), 'max': points.max(0).tolist()}
        keys = sorted({(min(tri_fs[i], tri_fs[j]), max(tri_fs[i], tri_fs[j])) for i, j in nonadj})
        by_set = {'/'.join(map(str, key)): sum(
            1 for i, j in nonadj if tuple(sorted((tri_fs[i], tri_fs[j]))) == key) for key in keys}
    result = {'triangles': len(tris), 'rawPairs': len(pairs), 'nonAdjacentOverlapPairs': len(nonadj),
              'byOriginalFaceSetPair': by_set, 'involvedTriangleCentroidBoundsWorld': bounds,
              'examples': nonadj[:8]}
    if return_pairs:
        result['nonAdjacentPairs'] = nonadj
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    t0 = time.perf_counter()
    with Path(bpy.data.filepath).open('rb') as stream:
        sha = hashlib.file_digest(stream, 'sha256').hexdigest()
    if sha != EXPECTED:
        raise RuntimeError('Unexpected R7 working copy SHA ' + sha)
    a = json.loads((E / 'female/template-arrays.json').read_text(encoding='utf-8'))
    base = np.load(E / 'warp-trial-vertices.npy').astype(np.float64)
    verts = np.array(a['vertices'], dtype=np.float64)
    faces = [tuple(int(i) for i in f['verts']) for f in a['faces']]
    face_sets = [int(f['faceSet']) for f in a['faces']]
    sets = {}
    for f in a['faces']:
        sets.setdefault(int(f['faceSet']), set()).update(int(i) for i in f['verts'])
    arm = sorted(sets[21] | sets[12])
    arm_only = sorted((sets[21] | sets[12]) - (sets[9] | sets[1]))

    obj = bpy.data.objects['CLOTHING']
    deps = bpy.context.evaluated_depsgraph_get()
    tree = BVHTree.FromObject(obj, deps)
    mat = np.array(obj.matrix_world, dtype=np.float64)
    inv = np.array(obj.matrix_world.inverted(), dtype=np.float64)

    projected = base.copy()
    displacement = []
    misses = 0
    for i in arm:
        loc = inv[:3, :3] @ base[i] + inv[:3, 3]
        hit, _, _, _ = tree.find_nearest(Vector(loc))
        if hit is None:
            misses += 1
            continue
        world = mat[:3, :3] @ np.array(hit, dtype=np.float64) + mat[:3, 3]
        projected[i] = world
        displacement.append(float(np.linalg.norm(projected[i] - base[i])))

    # Original template vertex order indices, not bm indices, identify face sets.
    n0, ar0 = poly_normals_area(base, faces)
    n1, ar1 = poly_normals_area(projected, faces)
    dot = np.sum(n0 * n1, axis=1)
    ratio_area = ar1 / np.maximum(ar0, 1e-30)
    # Edges from the template array; strength of screen only.
    edges = np.array(a['edges'], dtype=int)
    e0 = np.linalg.norm(base[edges[:, 0]] - base[edges[:, 1]], axis=1)
    e1 = np.linalg.norm(projected[edges[:, 0]] - projected[edges[:, 1]], axis=1)
    e_ratio = e1 / np.maximum(e0, 1e-30)
    arm_edge = np.array([bool(set(edges[k]) & set(arm)) for k in range(len(edges))])

    before_self = tri_overlaps(base, faces, face_sets)
    after_self = tri_overlaps(projected, faces, face_sets)

    # Same broad, adversarial target box as the previous surface screen. It is
    # not a semantically isolated sleeve, so reverse distances are a screen only.
    obj.data.calc_loop_triangles()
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
        'phase': 'exploratory hard surface projection of warped template arm only; not R8-01 acceptance',
        'source': bpy.data.filepath, 'sourceSha256': sha,
        'armFaceSetsProjected': [21, 12], 'projectedVertices': len(arm),
        'projectedUniqueVertices': len(set(arm)), 'misses': misses,
        'projectionDisplacement': quant(displacement),
        'faceFlip': {'faces': len(faces), 'normalDotBelowZero': int((dot < 0).sum()),
                     'normalDotBelow0_5': int((dot < 0.5).sum()),
                     'normalDotQuantiles': quant(dot),
                     'areaRatioQuantiles': quant(ratio_area),
                     'areaRatioBelow0_2': int((ratio_area < .2).sum())},
        'edgeStretch': {'all': quant(e_ratio), 'allAbove2': int((e_ratio > 2).sum()),
                        'edgesTouchingProjectedArm': int(arm_edge.sum()),
                        'armEdgeRatio': quant(e_ratio[arm_edge]),
                        'armAbove2': int((e_ratio[arm_edge] > 2).sum())},
        'selfOverlapAllTemplateTriangles': {'before': before_self, 'after': after_self},
        'reverseUnsafeBoxScreen': {'clothVerticesInBox': int(len(inds)), 'sampled': len(rev_before),
                                   'stride': stride, 'before': quant(rev_before), 'after': quant(rev_after),
                                   'fractionAfterWithin0_005': float(np.mean(np.asarray(rev_after) <= .005))},
        'limits': ['warp is affine/piecewise; projection is naive nearest CLOTHING surface and may cross parts',
                   'target is clothing exterior, not skin; no measured arm diameter / P95 10% decision',
                   'hard projection is not local ARAP; no deformation test / weight field',
                   'box reverse is not semantic sleeve coverage; no claim of bidirectional acceptance',
                   'no R8-01 pass; R9 remains blocked'],
        'seconds': time.perf_counter() - t0,
    }
    out = Path(args.out)
    # The cage has 20 triangles and the rest quads; store a padded rectangular
    # face array (last slot -1 for triangles) for NumPy round-trip.
    faces4 = np.full((len(faces), 4), -1, dtype=np.int32)
    for i, f in enumerate(faces):
        faces4[i, :len(f)] = f
    np.savez_compressed(out / 'arm-projection-trial1.npz',
                        vertices=projected.astype(np.float32),
                        faces4=faces4,
                        faceSet=np.array([int(f['faceSet']) for f in a['faces']], dtype=np.int32),
                        projectedArmIndex=np.array(arm, dtype=np.int32))
    (out / 'arm-projection-trial1.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print('ARM_PROJECT', json.dumps({
        'projected': len(arm), 'misses': misses,
        'flipDotBelowZero': report['faceFlip']['normalDotBelowZero'],
        'flipDotBelow0_5': report['faceFlip']['normalDotBelow0_5'],
        'areaRatioMin': min(ratio_area), 'minDot': float(dot.min()),
        'selfBefore': before_self['nonAdjacentOverlapPairs'], 'selfAfter': after_self['nonAdjacentOverlapPairs'],
        'revBeforeP50P95': [quant(rev_before)['p50'], quant(rev_before)['p95']],
        'revAfterP50P95': [quant(rev_after)['p50'], quant(rev_after)['p95']]}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
