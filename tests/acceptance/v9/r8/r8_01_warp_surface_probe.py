"""BVH surface screening of the warped CC0 cage against locked R7 CLOTHING.

Read-only feasibility probe. It does NOT project vertices, save a blend or claim
that the template is animation-ready. Cloth is the visible garment exterior,
not skin truth; distances are single-direction screens and all obvious limits
are recorded in the JSON.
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

ROOT = Path(__file__).resolve().parents[4]
E = ROOT / 'tests/acceptance/evidence/v9/r8/r8-01/template-probe'


def q(a):
    return {name: float(value) for name, value in zip(
        ('p00', 'p25', 'p50', 'p75', 'p90', 'p95', 'p99', 'max'),
        np.quantile(np.asarray(a, dtype=float), [0, .25, .5, .75, .9, .95, .99, 1]))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    t0 = time.perf_counter()
    source = Path(bpy.data.filepath)
    with source.open('rb') as stream:
        source_sha = hashlib.file_digest(stream, 'sha256').hexdigest()
    if source_sha != '22166252a47dd2684ea036360c2153a7f310d2932c9254400d4862af0770eb51':
        raise RuntimeError('Unexpected R7 working-copy SHA: ' + source_sha)
    arrays = json.loads((E / 'female/template-arrays.json').read_text(encoding='utf-8'))
    v = np.load(E / 'warp-trial-vertices.npy').astype(np.float64)
    faces = [tuple(int(i) for i in f['verts']) for f in arrays['faces']]
    fsets = {}
    for f in arrays['faces']:
        fsets.setdefault(int(f['faceSet']), set()).update(int(i) for i in f['verts'])

    obj = bpy.data.objects['CLOTHING']
    deps = bpy.context.evaluated_depsgraph_get()
    # BVHTree.FromObject evaluates in the object's local coordinates.
    cloth_tree = BVHTree.FromObject(obj, deps)
    inv = np.array(obj.matrix_world.inverted(), dtype=np.float64)
    mat = np.array(obj.matrix_world, dtype=np.float64)
    forward = {}
    forward_all = []
    nearest_world = []
    for i, p in enumerate(v):
        local = (inv[:3, :3] @ p + inv[:3, 3]).tolist()
        hit, normal, face, dist = cloth_tree.find_nearest(Vector(local))
        if hit is None:
            raise RuntimeError('No CLOTHING hit for template vertex %d' % i)
        world_hit = mat[:3, :3] @ np.array(hit, dtype=np.float64) + mat[:3, 3]
        d = float(np.linalg.norm(world_hit - p))
        forward_all.append(d)
        nearest_world.append(world_hit)
        for k, ids in fsets.items():
            if i in ids:
                forward.setdefault(k, []).append(d)
    labels = {21: 'upperArm', 12: 'forearm', 9: 'hand', 1: 'torso', 17: 'head'}
    regions = {name: {'faceSet': k, 'vertices': len(forward.get(k, [])),
                      'templateVertexToClothTriangleNearest': q(forward[k]) if k in forward else None}
               for k, name in labels.items()}
    regions['all'] = {'vertices': len(forward_all),
                      'templateVertexToClothTriangleNearest': q(forward_all)}

    # Template surface BVH for a reverse screen. Cannot claim full bidirectional
    # coverage from a box-selected garment-arm subset; label it explicitly.
    template_tree = BVHTree.FromPolygons([tuple(p) for p in v.tolist()], faces, all_triangles=False)
    all_v = np.empty(len(obj.data.vertices) * 3, dtype=np.float32)
    obj.data.vertices.foreach_get('co', all_v)
    local_v = all_v.reshape(-1, 3).astype(np.float64)
    world_v = local_v @ mat[:3, :3].T + mat[:3, 3]
    # Broad spatial box for the +Y sleeve exterior, avoiding other pieces.
    m = (world_v[:, 1] > .060) & (world_v[:, 2] > .052) & (world_v[:, 2] < .210) & (world_v[:, 0] < .06)
    idx = np.nonzero(m)[0]
    reverse = []
    for i in idx[::max(1, len(idx) // 12000)]:
        hit, _, _, _ = template_tree.find_nearest(Vector(world_v[i].tolist()))
        if hit is not None:
            reverse.append(float((hit - Vector(world_v[i].tolist())).length))
    out = Path(args.out)
    out.write_text(json.dumps({
        'phase': 'BVH single-direction screening of affine/height warped template; no projection/no acceptance',
        'source': str(source), 'sourceSha256': source_sha,
        'clothObject': obj.name, 'clothVertices': len(obj.data.vertices),
        'clothPolygons': len(obj.data.polygons),
        'noteForward': 'nearest point on the full CLOTHING triangle surface, which is the visible garment exterior, not body-under-cloth truth',
        'noteBandH': 'vertical scale + y scale + piecewise linear height warp; template remains one closed manifold, topology unchanged',
        'forwardTemplateVertexToClothSurface': regions,
        'reverseBoxSelectedClothingToTemplateSurface': {
            'boxWorld': {'yGreater': .060, 'zGreater': .052, 'zLess': .210, 'xLess': .060},
            'clothVerticesInBox': int(len(idx)), 'sampled': len(reverse), 'stride': max(1, len(idx) // 12000),
            'distances': q(reverse) if reverse else None,
            'warning': 'box subset mixes sleeve and torso/flank; reverse distances not full target coverage; sleeve is exterior of body'
        },
        'limits': ['not projected', 'not ARAP', 'no self-intersection test', 'no deformation test',
                   'no eye/mouth/neck/armpit/elbow/knee/clothing-boundary flow acceptance',
                   'does not alter R8-01 fail or R9 block'],
        'seconds': time.perf_counter() - t0
    }, indent=2, ensure_ascii=False), encoding='utf-8')
    print('WARP_SURFACE', json.dumps({k: regions[k] for k in ('upperArm', 'forearm', 'hand', 'all')}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
