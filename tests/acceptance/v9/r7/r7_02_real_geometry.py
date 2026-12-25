"""Independent 3D health of the reseam contact band on the assembled split mesh.

Measures, in world space, the non-adjacent triangle intersections of the local
region the reseam actually touches: band/island source faces, both generated
lids, and the original frame / retained source faces within 2.5-3 mm of the new
rim.  Every ring's projected self-crossing is re-derived from the unchanged
source coordinates.
"""
import json
import os
import sys
from collections import Counter
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import r7_02_lib as L
import r7_02_real_frame as F


def world_geo(ob):
    me = ob.data
    co = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    mw = np.array(ob.matrix_world, dtype=np.float64)
    p = co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
    lv = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    return p, lv.reshape(-1, 3).astype(np.int64)


def main():
    args = list(map(Path, sys.argv[sys.argv.index('--') + 1:]))
    parts, out, cache = args[:3]
    pairs_out = args[3] if len(args) > 3 else None
    part = json.loads((out / 'r7_02_partition.json').read_text(encoding='utf-8'))
    sel_path = Path(part['native_frame']['annotation'])
    ann = json.loads(sel_path.read_text(encoding='utf-8'))
    if ann['source_sha256'] != part['blend_sha256']:
        raise ValueError('geometry annotation differs from the partition source')
    co = np.memmap(cache / 'd1058.bin', mode='r', dtype='<f4').reshape(-1, 3)
    tri = np.memmap(cache / 'd1061.bin', mode='r', dtype='<i4').reshape(-1, 3)
    ids, _ = F.selection(ann['source_sha256'])
    band_ids, band_ann = F.selection(ann['source_sha256'], sel_path)
    if not np.array_equal(band_ann['ids_sha256'], ann['ids_sha256']):
        raise ValueError('selection changed under the geometry check')
    if ann.get('contacts_by_ring'):
        rings = [(r['edges'], r['patch'], r['ring_sha'],
                  np.asarray(ann['contacts_by_ring'][r['ring_sha']]['ring_ids']))
                 for r in ann['per_ring']]
        added = F.added_ids(ann)
    else:
        loops = list(F.cycles(F.census(tri[band_ids], len(co)), co))
        rings = [(len(lp), ann['contacts'][str(len(lp))]['patch'], F.ring_sha(lp), lp)
                 for lp in loops]
        added = np.zeros(0, dtype='<i4')
    rim = np.unique(np.concatenate([r[3] for r in rings]))
    rim_mm = co[rim].astype(np.float64) * 1000
    lo, hi = rim_mm.min(0) - 3.0, rim_mm.max(0) + 3.0

    def near(cent_mm):
        return np.all((cent_mm >= lo) & (cent_mm <= hi), axis=1)

    def near_faces(p, t):
        out = np.zeros(len(t), bool)
        for lo_i in range(0, len(t), 500000):
            j = slice(lo_i, lo_i + 500000)
            out[j] = near(p[t[j]].mean(1) * 1000)
        return out

    def crossing(lp):
        q = co[lp][:, 1:].astype(np.float64) * 1000
        A = q[:, None, :]
        B = np.roll(q, -1, axis=0)[:, None, :]
        C = q[None, :, :]
        D = np.roll(q, -1, axis=0)[None, :, :]
        cr = lambda u, v: u[..., 0] * v[..., 1] - u[..., 1] * v[..., 0]
        hit = ((cr(B - A, C - A) * cr(B - A, D - A) < 0) &
               (cr(D - C, A - C) * cr(D - C, B - C) < 0))
        return int(np.triu(hit, 1).sum())

    L.open_blend(str(parts))
    prov = dict(np.load(out / 'r7_02_provenance.npz'))
    local = {}
    for name in ('GLASSES', 'SKIN'):
        ob = bpy.context.scene.objects[name]
        p, t = world_geo(ob)
        m = prov[name]
        if len(m) != len(t):
            raise ValueError('provenance length mismatch: ' + name)
        nf = near_faces(p, t)
        if name == 'GLASSES':
            keep = (m < 0) | ((m >= 0) & nf)
            keep |= np.isin(m, np.setdiff1d(band_ids, ids))
        else:
            keep = (m == -4) | ((m >= 0) & nf)
        del nf
        f = t[keep]
        used = np.unique(f)
        remap = np.full(len(p), -1, np.int64)
        remap[used] = np.arange(len(used), dtype=np.int64)
        local[name] = (p[used], remap[f], m[keep])
        print(name, 'local faces', int(keep.sum()), 'verts', len(used),
              'generated', int((m[keep] < 0).sum()), flush=True)
        del p, t, f, used

    pts, faces, prov_ids, spans = [], [], [], [0]
    voff = 0
    for name, (p, t, m) in local.items():
        faces.append(t + voff)
        prov_ids.append(m)
        pts.append(p)
        voff += len(p)
        spans.append(len(t) + spans[-1])
    pts = np.concatenate(pts)
    faces = np.concatenate(faces)
    prov_ids = np.concatenate(prov_ids)
    print('trees faces', len(faces), 'verts', len(pts), flush=True)
    tree = BVHTree.FromPolygons(pts.tolist(), faces.tolist(), all_triangles=True, epsilon=0.)
    pairs = np.array(tree.overlap(tree), dtype=np.int32).reshape(-1, 2)
    pairs = pairs[pairs[:, 0] < pairs[:, 1]]
    share = (faces[pairs[:, 0], :, None] == faces[pairs[:, 1], None, :]).any(axis=(1, 2))
    nonadj = pairs[~share]
    g1 = spans[1]
    added_set = added
    cls = np.where(prov_ids < 0, 'generated',
                   np.where(np.isin(prov_ids, added_set), 'band_added', 'source'))
    pair_cls = []
    for a, b in nonadj.tolist():
        x, y = cls[a], cls[b]
        pair_cls.append('/'.join(sorted((x, y))))
    from collections import Counter
    cls_counts = Counter(pair_cls)
    kinds = [('GLASSES' if a < g1 else 'SKIN') + '/' + ('GLASSES' if b < g1 else 'SKIN')
             for a, b in nonadj.tolist()]
    counts = Counter(kinds)
    gen_pairs = [p for p, c in zip(nonadj.tolist(), pair_cls) if 'generated' in c]
    seen = {tuple(p): c for p, c in zip(nonadj.tolist(), pair_cls)}
    focus = gen_pairs[:20] if gen_pairs else nonadj[:20].tolist()
    samples = [{'classes': seen[tuple(p)],
                'objects': ('GLASSES' if p[0] < g1 else 'SKIN') + '/' +
                           ('GLASSES' if p[1] < g1 else 'SKIN'),
                'source_ids': [int(prov_ids[p[0]]), int(prov_ids[p[1]])],
                'centroid_mm': np.round(pts[faces[p[0]]].mean(0), 3).tolist()}
               for p in focus]
    # which ring does each generated-involved intersection sit on, and how deep
    ring_v = [co[x[3]].astype(np.float64) * 1000 for x in rings]
    ring_edges = [x[0] for x in rings]
    by_ring = {}
    depths = []
    deep_records = []
    gen_obj = {}
    gen_detail = {}
    buckets = [0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 10.0]
    bucket_n = [0] * len(buckets)
    for a, b in gen_pairs:
        q = pts[faces[a]].mean(0) * 1000
        d = [float(np.min(np.linalg.norm(v - q, axis=1))) for v in ring_v]
        k = int(np.argmin(d))
        by_ring[ring_edges[k]] = by_ring.get(ring_edges[k], 0) + 1
        src = faces[b] if prov_ids[a] < 0 else faces[a]
        gen = faces[a] if prov_ids[a] < 0 else faces[b]
        gi = a if prov_ids[a] < 0 else b
        gobj = 'GLASSES' if gi < g1 else 'SKIN'
        other = 'GLASSES' if (b if prov_ids[a] < 0 else a) < g1 else 'SKIN'
        gen_obj[gobj + '/' + other] = gen_obj.get(gobj + '/' + other, 0) + 1
        oname = 'generated' if prov_ids[b if prov_ids[a] < 0 else a] < 0 else (
            'band' if np.isin(prov_ids[b if prov_ids[a] < 0 else a], added_set) else 'source')
        gen_detail[gobj + '-vs-' + oname] = gen_detail.get(gobj + '-vs-' + oname, 0) + 1
        n = np.cross(pts[src[1]] - pts[src[0]], pts[src[2]] - pts[src[0]])
        ln = np.linalg.norm(n)
        if ln > 1e-18:
            n /= ln
            dep = float(np.max(np.abs((pts[gen] - pts[src[0]]) @ n))) * 1000
            depths.append(dep)
            for k, lim in enumerate(buckets):
                if dep <= lim:
                    bucket_n[k] += 1
            deep_records.append({'depth_mm': round(dep, 4), 'classes': seen[(a, b)],
                                 'source_ids': [int(prov_ids[a]), int(prov_ids[b])],
                                 'gen_verts_mm': np.round(pts[gen] * 1000, 3).tolist(),
                                 'src_verts_mm': np.round(pts[src] * 1000, 3).tolist()})
    deep_records.sort(key=lambda r: -r['depth_mm'])
    report = {
        'schema': 'r7_02_real_geometry.v1',
        'source_sha256': ann['source_sha256'], 'selection_sha256': L.fsha(sel_path),
        'split_sha256': L.fsha(parts),
        'local': {n: {'faces': len(local[n][1]),
                      'generated_faces': int((local[n][2] < 0).sum())}
                  for n in local},
        'solid_intersection_pairs': int(len(pairs)),
        'nonadjacent_intersection_pairs': int(len(nonadj)),
        'by_object_pair': {k: int(v) for k, v in counts.items()},
        'by_face_class': {k: int(v) for k, v in cls_counts.items()},
        'pairs_involving_generated': int(len(gen_pairs)),
        'generated_pairs_by_object': gen_obj,
        'generated_pairs_by_detail': gen_detail,
        'depth_buckets_mm': {str(lim): int(n) for lim, n in zip(buckets, bucket_n)},
        'by_nearest_ring_for_generated_pairs': by_ring,
        'generated_pair_source_plane_depth_mm': (
            {'min': round(float(np.min(depths)), 4), 'median': round(float(np.median(depths)), 4),
             'max': round(float(np.max(depths)), 4), 'n': len(depths)} if depths else None),
        'deepest_generated_pairs': deep_records[:10],
        'nonadjacent_samples': samples,
        'criterion': ('non-adjacent triangle intersections (no shared vertex) in the local '
                      'band + two lids + neighbour region must be 0; the neighbour window '
                      'is the rim bounding box + 3 mm on every axis'),
        'rings': [{'edges': e, 'patch': p, 'ring_sha': sha,
                   'yz_projected_self_crossings': crossing(ids_)}
                  for e, p, sha, ids_ in rings],
        'bands': ann.get('band'),
    }
    (out / 'r7_02_real_geometry.json').write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')
    if pairs_out is not None:
        dump = {'schema': 'r7_02_real_geometry_pairs.v1', 'split_sha256': report['split_sha256'],
                'selection_sha256': report['selection_sha256'],
                'pairs': [{'classes': c, 'source_ids': [int(prov_ids[a]), int(prov_ids[b])],
                          'objects': kinds[i]}
                          for i, (a, b) in enumerate(nonadj.tolist())
                          for c in [pair_cls[i]]]}
        Path(pairs_out).write_text(json.dumps(dump) + '\n', encoding='utf-8')
        print('PAIRS_DUMP', pairs_out, len(dump['pairs']), flush=True)
    print('GEOMETRY', json.dumps({k: report[k] for k in (
        'solid_intersection_pairs', 'nonadjacent_intersection_pairs', 'by_object_pair')}), flush=True)
    print('RINGS', json.dumps(report['rings']), flush=True)
    os._exit(0)


if __name__ == '__main__':
    main()
