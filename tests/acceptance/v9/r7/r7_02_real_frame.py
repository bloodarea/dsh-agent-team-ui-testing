"""Native-frame seam operations. NumPy only; inputs are the original indexed triangles.

The hand-reviewed face selection is asset specific (bound to the merged blend's
SHA-256), not a shader override. The source glasses are fused to cheek, nose and
hair. Five winding loops need narrow, curved fills, not a fan across each lens.
"""
from pathlib import Path
import hashlib
import itertools
import json

import numpy as np


MASK = Path(__file__).with_name('r7_02_real_selection.json')
BAND = Path(__file__).with_name('r7_02_real_selection_band.json')
FRAME = 5


def mask_path(path=None):
    return MASK if path is None else Path(path)


def mask_sha(path=None):
    with mask_path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def selection(source_sha, path=None):
    data = json.loads(mask_path(path).read_text(encoding='utf-8'))
    if source_sha != data['source_sha256']:
        raise ValueError('frame annotation is for a different source mesh')
    ids = np.concatenate([np.arange(i, i + n, dtype='<i4') for i, n in data['ranges']])
    if (len(ids) != data['faces'] or np.any(np.diff(ids) <= 0) or ids[0] < 0 or
            ids[-1] >= data['source_faces'] or hashlib.sha256(ids).hexdigest() != data['ids_sha256']):
        raise ValueError('invalid frame face mapping')
    return ids, data


def ring_sha(loop):
    """Stable identity of an unordered contact ring."""
    return hashlib.sha256(np.sort(np.asarray(loop, dtype='<i4')).tobytes()).hexdigest()


def contact_for(annotation, loop):
    """Per-ring sampling record, keyed by ring identity when the annotation has it."""
    by_ring = annotation.get('contacts_by_ring')
    if by_ring:
        rec = by_ring.get(ring_sha(loop))
        if rec is None:
            raise ValueError('contact ring missing from annotation')
        return rec
    rec = annotation['contacts'].get(str(len(loop)))
    if rec is None:
        raise ValueError('contact ring missing from annotation')
    return rec


def contact_lengths(annotation):
    """Contact ring sizes recorded by either annotation schema."""
    by_ring = annotation.get('contacts_by_ring')
    if by_ring:
        return sorted({int(rec['edges']) for rec in by_ring.values()})
    return sorted(map(int, annotation['contacts']))


def added_ids(annotation):
    """Every face this annotation adds to the reviewed selection, from its reasons."""
    chunks = []
    for rec in (annotation.get('added_face_reasons') or {}).values():
        for key in ('ranges', 'ranges_outer', 'ranges_inner'):
            for start, n in rec.get(key, []):
                chunks.append(np.arange(start, start + n, dtype='<i4'))
    return np.unique(np.concatenate(chunks)) if chunks else np.zeros(0, dtype='<i4')


def edges(tri):
    return tri[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2)


def census(tri, nv):
    e = edges(tri)
    key = e.min(1).astype(np.int64) * nv + e.max(1)
    _, idx, count = np.unique(key, return_index=True, return_counts=True)
    if np.any(count > 2):
        raise ValueError('nonmanifold frame edge')
    return e[idx[count == 1]]


def _skeleton(boundary, co=None):
    """Boundary graph, degree-2 pairing and the angle-ordered pinch options."""
    ends = [tuple(int(x) for x in e) for e in np.asarray(boundary, dtype=np.int64)]
    graph = {}
    for a, b in ends:
        graph.setdefault(a, []).append(b)
        graph.setdefault(b, []).append(a)
    if any(len(nb) not in (2, 4) for nb in graph.values()):
        raise ValueError('frame contact contains a pinch or loose end')
    base = {}
    for v, nb in graph.items():
        if len(nb) == 2:
            base[(v, 0)] = 1
            base[(v, 1)] = 0
    pinches = sorted(v for v, nb in graph.items() if len(nb) == 4)
    options = []
    for v in pinches:
        if co is None:
            raise ValueError('frame contact contains a pinch')
        d = np.asarray(co)[v] - np.asarray(co)[graph[v]]
        d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-12)
        scored = []
        for p in ((0, 1, 2, 3), (0, 2, 1, 3), (0, 3, 1, 2)):
            scored.append((float(d[p[0]] @ d[p[1]] + d[p[2]] @ d[p[3]]), p))
        # The rim wraps around the unselected gap at the pinch, so its two
        # passage edges are the most nearly parallel pair; validated below.
        scored.sort(key=lambda t: (-t[0], t[1]))
        options.append([p for _, p in scored])
    return ends, graph, base, pinches, options


def _trace(ends, graph, partner):
    pos = {(v, w): i for v, nb in graph.items() for i, w in enumerate(nb)}
    used, rings = set(), []
    for a, b in ends:
        key = (a, b) if a < b else (b, a)
        if key in used:
            continue
        ring, u, v = [], a, b
        while True:
            used.add((u, v) if u < v else (v, u))
            ring.append(u)
            w = graph[v][partner[(v, pos[(v, u)])]]
            u, v = v, w
            if (u, v) == (a, b):
                break
            if len(ring) > len(ends):
                raise ValueError('frame contact is not a closed ring')
        rings.append(np.array(ring, dtype=np.int32))
    return rings


def _valid_rings(rings, oriented):
    for ring in rings:
        forward = sum((int(a), int(b)) in oriented for a, b in zip(ring, np.roll(ring, -1)))
        if forward not in (0, len(ring)) or len(set(ring.tolist())) != len(ring):
            return False
    return True


def pinch_report(boundary, co):
    """Which angle pairs were available at each pinch and which one was used."""
    ends, graph, base, pinches, options = _skeleton(boundary, co)
    oriented = set(ends)
    records = []
    if not pinches:
        return records
    trace = None
    for combo in itertools.product(*options):
        partner = dict(base)
        for v, p in zip(pinches, combo):
            for i, j in ((p[0], p[1]), (p[2], p[3])):
                partner[(v, i)] = j
                partner[(v, j)] = i
        rings = _trace(ends, graph, partner)
        if _valid_rings(rings, oriented):
            trace = (combo, rings)
            break
    if trace is None:
        raise ValueError('no angle pairing yields simple contact rings')
    combo, rings = trace
    used = {v: p for v, p in zip(pinches, combo)}
    for v in pinches:
        d = np.asarray(co)[v] - np.asarray(co)[graph[v]]
        d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-12)
        rec = {'vertex': int(v), 'degree': 4,
               'neighbours': [int(x) for x in graph[v]],
               'angle_scores': [round(float(d[p[0]] @ d[p[1]] + d[p[2]] @ d[p[3]]), 6)
                                for p in ((0, 1, 2, 3), (0, 2, 1, 3), (0, 3, 1, 2))],
               'chosen_pairs': [[int(graph[v][i]) for i in (used[v][0], used[v][1])],
                                [int(graph[v][i]) for i in (used[v][2], used[v][3])]],
               'rings': [len(r) for r in rings if v in r]}
        records.append(rec)
    return records


def cycles(boundary, co=None):
    """Split a contact boundary into simple, consistently directed rings.

    A vertex with four boundary neighbours is a pinch: the rim touches itself,
    which is how a reseam band closes across the ends of the contact slot.  The
    two boundary edges of each passage are paired by the angle rule of
    :func:`_skeleton`, and the first pairing that yields simple, consistently
    directed rings is used.  Without ``co`` a pinch is rejected as before.
    """
    ends, graph, base, pinches, options = _skeleton(boundary, co)
    oriented = set(ends)
    if not pinches:
        for ring in _trace(ends, graph, base):
            yield ring
        return
    for combo in itertools.product(*options):
        partner = dict(base)
        for v, p in zip(pinches, combo):
            for i, j in ((p[0], p[1]), (p[2], p[3])):
                partner[(v, i)] = j
                partner[(v, j)] = i
        rings = _trace(ends, graph, partner)
        if _valid_rings(rings, oriented):
            for ring in rings:
                yield ring
            return
    raise ValueError('no angle pairing yields simple contact rings')


def fill(loop, points, conflict):
    """Minimum-squared-span triangulation of a closed spatial polygon.

    Dynamic programming in chord length order encourages short cross-seam
    spans. Existing non-rim edges are forbidden on BOTH source sides, since
    reusing one would give an edge four faces. Reject zero-area triangles.
    """
    n = len(loop)
    q = points[loop].astype(np.float64) * 1000  # mm
    dist = np.sum((q[:, None] - q[None, :]) ** 2, axis=2)
    cost = np.zeros((n, n))
    mid = np.zeros((n, n), dtype=np.int32)
    for span in range(2, n):
        i = np.arange(n - span)[:, None]
        j = i + span
        k = i + np.arange(1, span)
        a, b, c = dist[i, k], dist[k, j], dist[i, j]
        area16 = 4 * a * b - (a + b - c) ** 2
        scores = cost[i, k] + cost[k, j] + a + b
        scores[area16 <= 1e-14] = np.inf
        best = np.argmin(scores, axis=1)
        row = i[:, 0]
        mid[row, row + span] = k[row, best]
        cost[row, row + span] = np.where(conflict[row, row + span], np.inf, scores[row, best])
    if not np.isfinite(cost[0, -1]):
        raise ValueError('cannot close frame without a colliding diagonal')
    stack, out = [(0, n - 1)], []
    while stack:
        i, j = stack.pop()
        if j - i > 1:
            k = mid[i, j]
            out.append((i, k, j))
            stack.extend(((i, k), (k, j)))
    return loop[np.asarray(out)]


def caps(co, tri, frame, expect=None):
    """Return frame-oriented lid triangles plus contact tags and a measured census.

    Ring count is whatever the selection has.  A pinch is split into its two
    passages by :func:`cycles`; every ring is tagged from ``mean_y`` alone,
    never from the annotation.  ``expect`` is an optional
    ``[(edges, triangles), ...]`` regression expectation.
    """
    part = tri[frame]
    nv = len(co)
    boundary = census(part, nv)
    loops = list(cycles(boundary, co))
    if not loops or any(len(loop) < 3 for loop in loops):
        raise ValueError('native-frame boundary has a degenerate ring')
    rim = np.zeros(nv, dtype=bool)
    rim[boundary] = True
    local = tri[rim[tri].sum(axis=1) >= 2]
    e = edges(local)
    oriented = set(map(tuple, boundary.tolist()))
    index = np.full(nv, -1, dtype=np.int32)
    patches, tags, report = [], [], []
    for loop in loops:
        n = len(loop)
        index[loop] = np.arange(n)
        pair = index[e]
        pair = pair[np.all(pair >= 0, axis=1)]
        index[loop] = -1
        forbidden = np.zeros((n, n), dtype=bool)
        forbidden[pair[:, 0], pair[:, 1]] = True
        forbidden |= forbidden.T.copy()
        forbidden[0, -1] = False
        faces = fill(loop, co, forbidden)
        forward = sum((a, b) in oriented for a, b in zip(loop, np.roll(loop, -1)))
        if forward not in (0, n):
            raise ValueError('inconsistent directed frame rim')
        if forward * 2 > n:
            faces = faces[:, ::-1]
        # The tag comes from where the ring lies, so a reseamed or split ring
        # keeps the hair/skin meaning of its original contact.
        mean_y = float(co[loop, 1].mean())
        tag = ('hair_left' if mean_y < 0 else 'hair_right') if abs(mean_y) > .026 else 'skin'
        patches.append(faces)
        tags.extend([tag] * len(faces))
        xyz = co[faces].astype(np.float64) * 1000
        area = np.linalg.norm(np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0]), axis=1) / 2
        edge = np.linalg.norm(xyz - np.roll(xyz, 1, axis=1), axis=2)
        report.append(dict(edges=n, patch=tag, triangles=len(faces),
                           inconsistent_winding_edges=int(min(forward, n - forward)),
                           max_edge_mm=float(edge.max()), min_area_mm2=float(area.min()),
                           max_aspect=float((edge.max(axis=1)**2 / (2 * area)).max())))
    if expect is not None and [(r['edges'], r['triangles']) for r in report] != list(expect):
        raise ValueError('native-frame rings differ from the recorded regression')
    lid = np.concatenate(patches)
    closed = np.concatenate([part, lid])
    if len(census(closed, nv)) or len(np.unique(np.sort(closed, axis=1), axis=0)) != len(closed):
        raise ValueError('open or duplicate frame faces after capping')
    return lid, np.array(tags), report


def source_uv(co, tri, uvs, mi, faces, samples, new_points, corners=False):
    """Use one nearby original texel per closure triangle, without atlas interpolation.

    With ``corners`` the nearest source triangle's three atlas corners are copied
    as a whole, so the material index and the atlas stay paired (the skin is split
    over two materials, and mixing their islands would sample the wrong texture).
    """
    sample_center = co[tri[samples]].mean(axis=1)
    center = new_points[faces].mean(axis=1)
    closest = np.argmin(np.sum((center[:, None] - sample_center[None, :])**2, axis=2), axis=1)
    ids = samples[closest]
    if corners:
        return uvs.reshape(-1, 3, 2)[ids].reshape(-1, 2), mi[ids]
    uv = uvs.reshape(-1, 3, 2)[ids].mean(axis=1)
    return np.repeat(uv, 3, axis=0), mi[ids]


def double_closure(co, tri, uvs, mi, frame, annotation, eye_cut, after_eye_co, fit=None, mother=None,
                   smooth_uv=False, inset_mm=.06):
    """Two distinct local lids. The mother lid has an inset ring, never copied faces.

    All source vertices, UVs, material indices and polygon IDs are unchanged.
    The frame and mother share their measured original contact rims. Each mother
    closure retreats 0.06 mm into the retained volume so their interiors cannot
    be identical coplanar triangles. UVs for the new faces come from nearby
    annotated original frame/skin/hair texels on the corresponding side.
    """
    if (len(tri), len(co)) != (annotation['source_faces'], annotation['source_vertices']):
        raise ValueError('unexpected source dimensions')
    lid, _, report = caps(co, tri, frame)
    boundary = census(tri[frame], len(co))
    loops = list(cycles(boundary, co))
    rim = np.zeros(len(co), dtype=bool)
    rim[boundary] = True
    if rim[tri[eye_cut]].any():
        raise ValueError('eye patch touches native frame contact; cannot close independently')
    local_ids = np.flatnonzero(rim[tri].sum(axis=1) >= 2)
    mother_faces = tri[local_ids[~np.isin(local_ids, frame)]]
    mother_edge_keys = np.sort(edges(mother_faces), axis=1)
    mother_edge_keys = mother_edge_keys[:, 0].astype(np.int64) * len(co) + mother_edge_keys[:, 1]
    u, counts = np.unique(mother_edge_keys, return_counts=True)
    rim_keys = np.sort(boundary, axis=1)
    rim_keys = rim_keys[:, 0].astype(np.int64) * len(co) + rim_keys[:, 1]
    pos = np.searchsorted(u, rim_keys)
    if np.any(pos >= len(u)) or not np.array_equal(u[pos], rim_keys) or not np.all(counts[pos] == 1):
        raise ValueError('every contact edge must have exactly one retained source face')

    parts, uv_parts, mat_parts, labs, extra = [], [], [], [], []
    nv = len(after_eye_co)
    start = 0
    reports = []
    for loop, rec in zip(loops, report):
        n = len(loop)
        cap = lid[start:start+rec['triangles']]
        start += len(cap)
        contact = contact_for(annotation, loop)
        if contact['patch'] != rec['patch']:
            raise ValueError('contact tag differs from annotation')
        band_uv = None
        if smooth_uv:
            added = added_ids(annotation)
            if len(added):
                band_uv = (added, co[tri[added]].mean(axis=1))
        # cap's area-weighted normal points from frame interior into the retained
        # mother volume. The recessed inner ring uses new, independent indices.
        p = co[cap].astype(np.float64)
        normals = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        normal = normals.sum(axis=0)
        normal /= np.linalg.norm(normal)
        rim_ids = mother[loop] if mother is not None else loop
        rim_xyz = after_eye_co[rim_ids]
        inset = rim_xyz + normal[None, :] * (inset_mm / 1000)
        inner = np.arange(n, dtype=np.int32) + nv
        mapping = dict(zip(loop.tolist(), inner.tolist()))
        wanted = set(loop.tolist())
        rim_edges = np.array([(a, b) for a, b in boundary.tolist() if a in wanted and b in wanted])
        if len(rim_edges) != n:
            raise ValueError('rim is not a simple contact loop')
        a, b = rim_edges.T
        ia = np.array([mapping[i] for i in a], dtype=np.int32)
        ib = np.array([mapping[i] for i in b], dtype=np.int32)
        interior = np.array([[mapping[i] for i in f] for f in cap[:, ::-1]], dtype=np.int32)
        if mother is not None:
            a,b=mother[a],mother[b]
            rim_edges=np.column_stack((a,b))
        new_points = inset.astype(np.float32)
        if fit is not None and rec['patch'] == 'skin':
            surface = fit['loops'][str(n)]
            if not np.array_equal(surface['ring_ids'], loop) or not np.array_equal(surface['cap_face_ids'], cap):
                raise ValueError('fit constraints do not match the original contact topology')
            by_vertex = dict(zip(loop.tolist(), rim_xyz[:,0]*1000-np.asarray(surface['rim_x_fit_mm'])))
            residual = np.array([[by_vertex[v] for v in row] for row in cap]).mean(axis=1)
            centers = co[cap].mean(axis=1).astype(np.float64)
            front = np.array([np.inf if v is None else v for v in surface['centroid_frame_front_x_mm']])
            # The retained rim is a hard geometric constraint. Interior points
            # follow the fitted skin's curvature plus interpolated rim residual,
            # without rising above the original frame's front surface.
            target = np.asarray(surface['centroid_x_fit_mm']) + .85*residual
            centers[:,0] = np.minimum(target, front-.08)/1000
            # A centroid inside each minimum-span triangle reduces the angular
            # transitions across the lid. No source or frame vertex is moved.
            c = np.arange(len(interior),dtype=np.int32)+nv+n
            interior = np.concatenate([np.column_stack((interior[:,j],interior[:,(j+1)%3],c)) for j in range(3)])
            new_points=np.concatenate([new_points,centers.astype(np.float32)])
        mom = np.concatenate([np.column_stack((a, b, ib)), np.column_stack((a, ib, ia)), interior])
        all_co = np.concatenate([after_eye_co, *extra, new_points])
        mom_boundary = census(mom, len(all_co))
        if set(map(tuple, mom_boundary)) != set(map(tuple, rim_edges)):
            raise ValueError('mother closure has changed the directed contact rim')
        if len(np.unique(np.sort(mom, axis=1), axis=0)) != len(mom):
            raise ValueError('duplicate mother closure triangle')
        v = all_co[mom].astype(np.float64) * 1000
        area = np.linalg.norm(np.cross(v[:, 1]-v[:, 0], v[:, 2]-v[:, 0]), axis=1)/2
        if not np.all(np.isfinite(area)) or np.any(area <= 0):
            raise ValueError('zero area or nonfinite mother closure')
        extra.append(new_points)
        nv += len(new_points)
        for faces, key, label in (
                (cap, 'frame_sample_faces', FRAME),
                (mom, 'mother_sample_faces', 0 if rec['patch'] == 'skin' else 1)):
            samples = np.array(contact[key], dtype=np.int32)
            if fit is not None and key == 'mother_sample_faces' and label == 1:
                samples = np.array(fit['loops'][str(n)][key], dtype=np.int32)
            if np.any(np.isin(samples, eye_cut)) or np.any(np.isin(samples, frame) != (label == FRAME)):
                raise ValueError('cap sample no longer belongs to the annotated source side')
            if smooth_uv and band_uv is not None and rec['patch'] == 'skin':
                # The flush lid replaces the removed skin strip, so it carries
                # that strip's own atlas triangle.  A lid that pokes a fraction
                # of a millimetre into its neighbours then keeps their texture.
                centre = all_co[faces].mean(axis=1)
                dist = ((centre[:, None, :] - band_uv[1][None, :, :]) ** 2).sum(axis=2)
                near = band_uv[0][np.argmin(dist, axis=1)]
                uv = uvs.reshape(-1, 3, 2)[near].reshape(-1, 2)
                mat = mi[near]
            else:
                uv, mat = source_uv(co, tri, uvs, mi, faces, samples, all_co, corners=smooth_uv)
            parts.append(faces)
            uv_parts.append(uv)
            mat_parts.append(mat)
            labs.append(np.full(len(faces), label, dtype=np.int8))
        reports.append(dict(rec, mother_triangles=len(mom), mother_inset_mm=inset_mm,
                            mother_min_area_mm2=float(area.min()), mother_label=int(labs[-1][0]),
                            frame_cap_local_range=[sum(len(t) for t in parts[:-2]), sum(len(t) for t in parts[:-1])],
                            mother_cap_local_range=[sum(len(t) for t in parts[:-1]), sum(len(t) for t in parts)]))
    return (np.concatenate(extra), np.concatenate(parts), np.concatenate(uv_parts),
            np.concatenate(mat_parts), np.concatenate(labs), reports)
