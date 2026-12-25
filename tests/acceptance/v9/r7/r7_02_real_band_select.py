"""Build the reseam-band native-frame selection (V9 R7-02 realistic, rework v4).

Reuses the reviewed 38,408-face frame and the lead's band probe verbatim:
every non-frame ROI face whose geodesic distance to the two skin contact rims
(323 / 411) is <= 1.5 mm joins GLASSES, and the 207-face skin island enclosed
by the frame (ring 87) is forced in.  Nothing here moves a source vertex.

Adds: pinch splitting through the generalised ``cycles``, per-ring source-side
sampling faces, the measured eye-patch guard, per-side width/residual readings
and a per-face reason record for every added face.
"""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra, connected_components
from scipy.spatial import cKDTree

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import r7_02_real_frame as F

CACHE = Path(r'E:\DSH-R7-162770c5\real')
SOURCE_SHA = 'd531dba87079dcbfeb5f19f8d30bc17814139f19a9ae455faeabea3c7a7631cc'
WIDTH_MM = 1.5
EYE_PROVENANCE = CACHE / 'native/ev/r7_02_provenance.npz'
STATE = CACHE / 'v4/band_state.npz'


def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def ranges(ids):
    ids = np.asarray(ids, dtype='<i4')
    return [[int(x[0]), len(x)] for x in np.split(ids, np.flatnonzero(np.diff(ids) > 1) + 1)]


def main():
    co = np.memmap(CACHE / 'd1058.bin', mode='r', dtype='<f4').reshape(-1, 3)
    tri = np.memmap(CACHE / 'd1061.bin', mode='r', dtype='<i4').reshape(-1, 3)
    ids = np.load(CACHE / 'id.npy')
    d = np.load(CACHE / 'roi.npz')
    rv, tr, vids = d['co'], d['tri'], d['vids']
    if tri.shape != (8022220, 3) or co.shape != (4009244, 3):
        raise ValueError('unexpected source dimensions')
    if len(ids) != 38408 or not np.all(np.diff(ids) > 0):
        raise ValueError('unexpected reviewed face ids')
    sel0, base = F.selection(SOURCE_SHA)
    if not np.array_equal(sel0, ids):
        raise ValueError('id.npy differs from the reviewed annotation')
    base_sha = F.mask_sha()
    ann0 = json.loads(F.MASK.read_text(encoding='utf-8'))
    orig = np.isin(d['ids'], ids)
    prov = np.load(EYE_PROVENANCE)
    eye_g = np.unique(np.concatenate([prov['EYE_L'], prov['EYE_R']]))
    eye = np.isin(d['ids'], eye_g)
    if len(np.setdiff1d(eye_g, d['ids'])):
        raise ValueError('eye patch is outside the ROI cache')

    loops0 = list(F.cycles(F.census(tri[ids], len(co))))
    skin0 = [lp for lp in loops0 if ann0['contacts'][str(len(lp))]['patch'] == 'skin']
    island_ring = next(lp for lp in skin0 if len(lp) == 87)
    skin = [lp for lp in skin0 if len(lp) != 87]

    # ---- measured bulge: robust local skin fit, the "bulge > x mm" reading ----
    q0 = rv[tr]
    fc0 = q0.mean(1)
    nrm = np.cross(q0[:, 1] - q0[:, 0], q0[:, 2] - q0[:, 0])
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
    skin_pool = ((~orig) & (d['rgb'][:, 0] > 150) & (d['rgb'][:, 1] > 100)
                 & (nrm[:, 0] > .35) & (fc0[:, 0] > 45))
    pool = fc0[skin_pool]
    tree_skin = cKDTree(pool[:, 1:])

    def fit_batch(pts):
        out = np.empty(len(pts))
        for lo in range(0, len(pts), 2000):
            q = pts[lo:lo + 2000]
            ds, ix = tree_skin.query(q[:, 1:], k=1000, distance_upper_bound=4)
            good = np.isfinite(ds)
            ds = np.where(good, ds, 1.0)
            ix = np.where(good, ix, 0)
            s = pool[ix]
            dy, dz = (s[:, :, 1:] - q[:, None, 1:]).transpose(2, 0, 1)
            a = np.stack([np.ones_like(dy), dy, dz, dy * dy, dy * dz, dz * dz], axis=2)
            w = np.exp(-ds ** 2 / (2 * 1.6 ** 2)) * good
            for _ in range(3):
                AtA = np.einsum('bki,bkj,bk->bij', a, a, w)
                Aty = np.einsum('bki,bk,bk->bi', a, s[:, :, 0], w)
                c = np.linalg.solve(AtA + np.eye(6)[None] * 1e-9, Aty[:, :, None])[:, :, 0]
                err = s[:, :, 0] - np.einsum('bki,bi->bk', a, c)
                w = np.exp(-ds ** 2 / (2 * 1.6 ** 2)) * good * np.minimum(
                    1, .3 / np.maximum(np.abs(err), 1e-6))
            out[lo:lo + 2000] = c[:, 0]
        return out

    iris = {'R': np.array([21.795, 407.191]), 'L': np.array([-18.003, 407.013])}
    cent = rv[tr].mean(1)
    sig = [WIDTH_MM, base_sha, sha(EYE_PROVENANCE), str(len(ids))]
    sig_sha = hashlib.sha256(json.dumps(sig).encode()).hexdigest()[:16]
    if STATE.exists() and np.load(STATE)['signature'].item() == sig_sha:
        st = np.load(STATE)
        forced, grow, selected = st['forced'], st['grow'], st['selected']
        fd, sign, res, sel_ids = st['fd'], st['sign'], st['res'], st['sel_ids']
        sides = json.loads(st['sides'].item())
        print('BAND_STATE cached', sig_sha, flush=True)
    else:
        part = tr[~orig]
        e = np.unique(np.sort(part[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1), axis=0)
        dd = np.linalg.norm(rv[e[:, 0]] - rv[e[:, 1]], axis=1)
        G = coo_matrix((dd, (e[:, 0], e[:, 1])), shape=(len(rv), len(rv))).tocsr()
        G = G + G.T
        rim_v = np.searchsorted(vids, np.concatenate(skin))
        gd = dijkstra(G, directed=False, indices=rim_v, min_only=True, limit=3.0)
        gi = dijkstra(G, directed=False, indices=np.searchsorted(vids, island_ring),
                      min_only=True, limit=7)
        forced = (gi[tr] < 7).any(1) & ~orig
        if int(forced.sum()) != 207:
            raise ValueError('enclosed island is not the expected 207 faces')
        base_sel = orig | forced
        fd = gd[tr].min(1)
        grow = (fd <= WIDTH_MM) & ~base_sel
        selected = base_sel | grow
        sel_ids = np.sort(d['ids'][selected].astype('<i4'))
        if len(sel_ids) != 46788 or not np.all(np.diff(sel_ids) > 0):
            raise ValueError('unexpected reseam face count')
        near = rim_v[cKDTree(rv[rim_v][:, 1:]).query(cent[:, 1:])[1]]
        radial = np.zeros((len(tr), 2))
        for lp in skin:
            loc = np.searchsorted(vids, lp)
            key = 'R' if rv[loc, 1].mean() > 0 else 'L'
            m = np.isin(near, loc)
            uu = rv[near[m], 1:] - iris[key]
            uu /= np.maximum(1e-12, np.linalg.norm(uu, axis=1, keepdims=True))
            radial[m] = uu
        sign = np.sign(np.einsum('ij,ij->i', cent[:, 1:] - rv[near, 1:], radial))
        cand = np.flatnonzero(grow)
        res = np.full(len(tr), np.nan)
        res[cand] = cent[cand, 0] - fit_batch(cent[cand])
        sides = {}
        for s, name in ((1, 'outer'), (-1, 'inner')):
            m = cand[sign[cand] == s]
            sides[name] = {'faces': int(len(m)),
                           'fd_mm_percentiles': np.round(
                               np.percentile(fd[m], [5, 50, 95]), 3).tolist(),
                           'bulge_mm_percentiles': np.round(
                               np.percentile(res[m], [5, 50, 95]), 3).tolist(),
                           'faces_bulge_gt_0.15mm': int((res[m] > .15).sum())}
        np.savez_compressed(STATE, signature=np.array(sig_sha), forced=forced, grow=grow,
                            selected=selected, sel_ids=sel_ids, fd=fd, sign=sign, res=res,
                            sides=np.array(json.dumps(sides)))
        print('BAND_STATE saved', sig_sha, flush=True)

    # ---- hole fill: every pocket enclosed by the band travels with the frame ----
    # A pocket left out would stay SKIN as a floating island inside GLASSES and
    # would need its own tiny cap at each end.  Enclosure is decided on the
    # ROI face graph and then re-checked against the full mesh edge neighbours.
    GG = np.load(CACHE / 'graph.npz')
    nbr_count = np.bincount(np.concatenate([GG['f'], GG['g']]), minlength=len(tr))
    ns = np.flatnonzero(~selected)
    remap = np.full(len(tr), -1, np.int64)
    remap[ns] = np.arange(len(ns))
    fa, fb = GG['f'], GG['g']
    kk = (remap[fa] >= 0) & (remap[fb] >= 0)
    comp = connected_components(coo_matrix(
        (np.ones(int(kk.sum()), np.int8), (remap[fa[kk]], remap[fb[kk]])),
        shape=(len(ns), len(ns))).tocsr(), directed=False)
    nc = comp[0]
    lab = comp[1]
    size = np.bincount(lab, minlength=nc)
    missing = np.bincount(lab, weights=(nbr_count[ns] < 3), minlength=nc)
    touch = np.zeros(nc, int)
    cross = lab[remap[fa[kk]]] != lab[remap[fb[kk]]]
    np.add.at(touch, lab[remap[fa[kk]]][cross], 1)
    np.add.at(touch, lab[remap[fb[kk]]][cross], 1)
    eye_n = np.bincount(lab, weights=eye[ns], minlength=nc)
    cand = np.flatnonzero((size > 0) & (size <= 2000) & (missing == 0) & (touch == 0)
                          & (eye_n == 0))
    fill = np.zeros(len(tr), bool)
    pockets = []
    for k in cand:
        faces = ns[lab == k]
        fill[faces] = True
        q = rv[np.unique(tr[faces])]
        pockets.append({'faces': int(len(faces)),
                        'face_ids_sha256': hashlib.sha256(
                            np.sort(d['ids'][faces].astype('<i4')).tobytes()).hexdigest(),
                        'xyz_mm_min': np.round(q.min(0), 3).tolist(),
                        'xyz_mm_max': np.round(q.max(0), 3).tolist(),
                        'ids_first': np.sort(d['ids'][faces]).tolist()[:8]})
    if fill.any():
        vfill = np.unique(tr[np.flatnonzero(fill)].ravel())
        vglob = vids[vfill]
        cand_f = np.zeros(len(tr), bool)
        for lo in range(0, len(tr), 200000):
            j = slice(lo, lo + 200000)
            cand_f[j] = np.isin(tr[j], vfill).any(1)
        cf = np.flatnonzero(cand_f)
        emap = {}
        for f in cf.tolist():
            for u, v in ((tr[f][0], tr[f][1]), (tr[f][1], tr[f][2]), (tr[f][2], tr[f][0])):
                emap.setdefault((min(u, v), max(u, v)), []).append(f)
        new_ids = np.sort(np.concatenate([sel_ids, d['ids'][np.flatnonzero(fill)]]).astype('<i4'))
        bad = []
        for f in np.flatnonzero(fill).tolist():
            for u, v in ((tr[f][0], tr[f][1]), (tr[f][1], tr[f][2]), (tr[f][2], tr[f][0])):
                others = [g for g in emap[(min(u, v), max(u, v))] if g != f]
                if len(others) != 1 or not np.isin(d['ids'][others[0]], new_ids):
                    bad.append(int(d['ids'][f]))
        if bad:
            raise ValueError('hole fill face has a non-selected edge neighbour: %s' % bad[:5])
        selected = selected | fill
        sel_ids = new_ids
        print('HOLE_FILL', int(fill.sum()), 'faces in', len(pockets), 'pockets', flush=True)
    else:
        print('HOLE_FILL 0 faces', flush=True)

    # ---- eye-patch guard, measured before anything is generated ----
    eye_v = np.zeros(len(rv), bool)
    eye_v[tr[eye].ravel()] = True
    eye_faces_in_band = int((grow & eye).sum())
    boundary = F.census(tri[sel_ids], len(co))
    rim_on_eye = int(np.isin(np.searchsorted(vids, np.unique(boundary)),
                             np.flatnonzero(eye_v)).sum())
    if eye_faces_in_band or rim_on_eye:
        raise ValueError('reseam band touches the eye patch; reduce the inner width')

    # ---- rings ----
    loops = list(F.cycles(boundary, co))
    ortho = set(map(tuple, boundary.tolist()))
    for lp in loops:
        fw = sum((a, b) in ortho for a, b in zip(lp, np.roll(lp, -1)))
        print('RING', len(lp), 'forward', fw,
              'mean_y_mm', round(float(co[lp, 1].mean() * 1000), 3), flush=True)
    deg = {}
    for a, b in boundary.tolist():
        deg[a] = deg.get(a, 0) + 1
        deg[b] = deg.get(b, 0) + 1
    pinch = {}
    for v, n in deg.items():
        if n != 2:
            pinch[str(int(v))] = {'degree': int(n),
                                  'world_mm': np.round(co[v] * 1000, 3).tolist(),
                                  'ring_shas': sorted(F.ring_sha(lp) for lp in loops if v in lp)}
    lid, tags, report = F.caps(co, tri, sel_ids)
    if sum(r['triangles'] for r in report) != len(lid):
        raise ValueError('cap census mismatch')

    # ---- per-ring retained-side sampling faces and residual ----
    bset = np.searchsorted(vids, boundary)
    inc = np.zeros(len(tr), bool)
    for lo in range(0, len(tr), 100000):
        j = slice(lo, lo + 100000)
        inc[j] = np.isin(tr[j], bset).any(1)
    incf = np.flatnonzero(inc)
    nvloc = len(rv)
    ee = tr[incf][:, [[0, 1], [1, 2], [2, 0]]].reshape(len(incf), 3, 2)
    ekey = (ee.min(2).astype(np.int64) * nvloc + ee.max(2)).ravel()
    order = np.argsort(ekey, kind='stable')
    ekey = ekey[order]
    eface = np.repeat(incf, 3)[order]
    bkey = np.sort(np.searchsorted(vids, boundary), axis=1)
    bkey = bkey[:, 0].astype(np.int64) * nvloc + bkey[:, 1]
    lo_ix = np.searchsorted(ekey, bkey, 'left')
    hi_ix = np.searchsorted(ekey, bkey, 'right')
    if np.any(hi_ix - lo_ix != 2):
        raise ValueError('contact edge does not have exactly two adjacent faces')
    pair = np.stack([eface[lo_ix], eface[lo_ix + 1]], axis=1)
    if not np.all(selected[pair].sum(axis=1) == 1):
        raise ValueError('contact edge is not one selected and one retained face')
    bnd_list = boundary.tolist()
    contacts = {}
    rim_res = {}
    for lp, rec in zip(loops, report):
        wanted = set(lp.tolist())
        pos = [i for i, (a, b) in enumerate(bnd_list) if a in wanted and b in wanted]
        if len(pos) != len(lp):
            raise ValueError('ring is not a simple contact loop')
        rows = pair[np.asarray(pos)]
        inside = np.where(selected[rows[:, 0]], rows[:, 0], rows[:, 1])
        outside = np.where(selected[rows[:, 0]], rows[:, 1], rows[:, 0])
        rgb = d['rgb']
        if rec['patch'] == 'skin':
            out = outside[(rgb[outside, 0] >= 143) & (rgb[outside, 1] >= 90)]
        else:
            out = outside[(rgb[outside, 0] >= 85) & (rgb[outside, 1] >= 50)]
        if len(out) == 0:
            raise ValueError('missing retained-side source colour samples')
        if np.any(np.isin(d['ids'][out], eye_g)) or np.any(np.isin(d['ids'][inside], eye_g)):
            raise ValueError('sampling face belongs to the eye patch')
        if np.any(~np.isin(d['ids'][inside], sel_ids)):
            raise ValueError('frame-side sample is outside the new selection')
        key = F.ring_sha(lp)
        contacts[key] = dict(rec, ring_sha=key, ring_ids=lp.tolist(),
                             mother_sample_faces=d['ids'][np.unique(out)].tolist(),
                             frame_sample_faces=d['ids'][np.unique(inside)].tolist())
        if rec['patch'] == 'skin':
            r = co[lp, 0] * 1000 - fit_batch(co[lp] * 1000)
            rim_res[key] = np.round(np.percentile(r, [10, 50, 90, 100]), 3).tolist()

    # ---- per-face reason record for every added face ----
    added = np.sort(np.setdiff1d(sel_ids, ids))
    island_ids = np.sort(d['ids'][forced].astype('<i4'))
    band_ids = d['ids'][grow]
    reason = {
        'island_207': {'faces': int(len(island_ids)), 'ids_sha256': hashlib.sha256(
            island_ids).hexdigest(), 'ranges': ranges(island_ids),
            'reason': 'skin shell fully enclosed by the reviewed frame (ring 87); no connected '
                      'path to the main face, so it must travel with the frame'},
        'band_1.5mm': {'faces': int(len(band_ids)), 'ids_sha256': hashlib.sha256(
            np.sort(band_ids).astype('<i4')).hexdigest(),
            'ranges_outer': ranges(np.sort(d['ids'][grow & (sign >= 0)]).astype('<i4')),
            'ranges_inner': ranges(np.sort(d['ids'][grow & (sign < 0)]).astype('<i4')),
            'reason': 'retained front skin within 1.5 mm geodesic of the 323/411 contact rims; '
                      'measured bulge against the local robust skin fit is the lip that shows '
                      'as a bright contour when the frame is hidden'},
        'hole_fill': {'faces': int(fill.sum()),
                      'ids_sha256': hashlib.sha256(
                          np.sort(d['ids'][fill].astype('<i4')).tobytes()).hexdigest(),
                      'ranges': ranges(np.sort(d['ids'][fill].astype('<i4'))),
                      'pockets': pockets,
                      'reason': 'non-selected pockets fully enclosed by the 1.5 mm band; '
                                'leaving them out would keep floating SKIN islands inside '
                                'GLASSES and force one tiny cap per pocket'},
    }
    added_sha = hashlib.sha256(added).hexdigest()
    if int(reason['island_207']['faces'] + reason['band_1.5mm']['faces']
           + reason['hole_fill']['faces']) != len(added):
        raise ValueError('added-face reason census mismatch')

    # ring self-intersection, projected in YZ (the view axis of the close-up rig)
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

    per_ring = []
    for lp, rec in zip(loops, report):
        q = co[lp].astype(np.float64)
        c = q - q.mean(axis=0)
        _, s, vt = np.linalg.svd(c, full_matrices=False)
        per_ring.append({'edges': len(lp), 'patch': rec['patch'], 'ring_sha': F.ring_sha(lp),
                         'mean_y_mm': round(float(co[lp, 1].mean() * 1000), 3),
                         'yz_crossings': crossing(lp),
                         'planarity_s2_over_s1': round(float(s[1] / max(s[0], 1e-30)), 6),
                         'rim_minus_skin_fit_mm': rim_res.get(F.ring_sha(lp))})

    # connectivity of the new selection through the ROI face graph
    remap = np.searchsorted(sel_ids.astype(np.int64), d['ids'])
    remap2 = np.full(len(d['ids']), -1, np.int64)
    have = remap < len(sel_ids)
    remap2[have] = remap[have]
    a, b = GG['f'], GG['g']
    keep = (remap2[a] >= 0) & (remap2[b] >= 0)
    cg = coo_matrix((np.ones(int(keep.sum()), np.int8), (remap2[a[keep]], remap2[b[keep]])),
                    shape=(len(sel_ids), len(sel_ids))).tocsr()
    ncomp = int(connected_components(cg, directed=False)[0])
    if ncomp != 1:
        raise ValueError('reseam selection is not one connected region')

    out = {
        'schema': 'r7_02_real_selection_band.v1',
        'source_sha256': SOURCE_SHA,
        'source_faces': len(tri), 'source_vertices': len(co),
        'faces': int(len(sel_ids)), 'ids_sha256': hashlib.sha256(sel_ids).hexdigest(),
        'ranges': ranges(sel_ids),
        'annotation_method': (
            'Reviewed 38,408-face native frame plus a geodesic 1.5 mm reseam band on the '
            'non-frame ROI faces around the two skin contact rims (323/411), plus the '
            '207-face island enclosed by ring 87. Source vertices, UV and materials '
            'unchanged; every added face has a recorded reason.'),
        'base_selection': {'path': str(F.MASK), 'sha256': base_sha,
                           'ids_sha256': ann0['ids_sha256'], 'faces': int(len(ids))},
        'review_images_sha256': {k: sha(CACHE / k) for k in ('vis.png', 'edges.png')},
        'eye_patch': {'source': str(EYE_PROVENANCE), 'sha256': sha(EYE_PROVENANCE),
                      'faces': int(len(eye_g)),
                      'band_faces_touching_eye': eye_faces_in_band,
                      'new_rim_vertices_on_eye_faces': rim_on_eye,
                      'verdict': 'the 1.5 mm band stays clear of the eye patch on both sides'},
        'band': {'width_mm': WIDTH_MM, 'base_faces': int(len(ids)),
                 'island_forced_faces': int(forced.sum()), 'grown_faces': int(grow.sum()),
                 'hole_fill_faces': int(fill.sum()),
                 'faces': int(len(sel_ids)), 'added_faces': int(len(added)),
                 'added_ids_sha256': added_sha, 'sides': sides,
                 'pinches': pinch, 'selection_components': ncomp},
        'per_ring': per_ring,
        'added_face_reasons': reason,
        'contacts_by_ring': contacts,
    }
    path = F.BAND
    path.write_text(json.dumps(out, separators=(',', ':')) + '\n', encoding='utf-8')
    read_ids, _ = F.selection(SOURCE_SHA, path)
    if not np.array_equal(read_ids, sel_ids):
        raise ValueError('written selection does not round-trip')
    print('BAND_SELECTION_OK', len(sel_ids), len(ranges(sel_ids)), out['ids_sha256'], sha(path),
          flush=True)
    print(json.dumps({'loops': sorted(len(l) for l in loops), 'per_ring': per_ring,
                      'sides': sides, 'pinch': pinch, 'eye': out['eye_patch']}, indent=1))


if __name__ == '__main__':
    main()
