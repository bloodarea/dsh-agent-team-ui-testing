"""Recess the anime eye and fringe closures without moving a source vertex.

The splitter supplies *simple* fans with directed rim edges. A fixed-depth hub
does not stop a long slanted triangle from crossing the visible eye. Add a
short tunnel before the fan. Use (hub, vertex), NOT vertex alone, for the inner
ring: two simple loops may touch at a pinch without sharing a tunnel edge.
"""
import numpy as np


def _edge_counts(t):
    edges = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    edges.sort(axis=1)
    # Packed edge (not a triple); all input ids are nonnegative int32.
    return np.unique((edges[:, 0].astype(np.int64) << 32) + edges[:, 1],
                     return_counts=True)


def _check(before, after, xyz):
    # A cap must have exactly the original directed rim and pair every other edge.
    a, ca = _edge_counts(before)
    b, cb = _edge_counts(after)
    if (ca > 2).any() or (cb > 2).any() or not np.array_equal(a[ca == 1], b[cb == 1]):
        raise ValueError('open or nonmanifold collar')
    if not np.array_equal(before[:, :2], after[:len(before), :2]):
        raise ValueError('rim winding changed')
    if len(np.unique(np.sort(after, axis=1), axis=0)) != len(after):
        raise ValueError('duplicate collar triangle')
    area2 = _double_area(xyz, after)
    if not np.isfinite(area2).all() or (area2 < 1e-18).any():
        raise ValueError('degenerate collar triangle')
    return int((cb == 1).sum())


def _double_area(xyz, faces):
    # Match r7_02_valid.py, including the float32 arithmetic of the saved mesh.
    p = xyz[faces].astype(np.float32, copy=False)
    return np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)


def _repair_zero_area(xyz, faces, nv):
    """Adjust generated cap points by micrometres if a fan is collinear."""
    area2 = _double_area(xyz, faces)
    if not np.isfinite(area2).all():
        raise ValueError('nonfinite generated cap')
    initial_bad = int((area2 < 1e-18).sum())
    if not initial_bad:
        return dict(initial_zero_area=0, adjusted_vertices=0, max_adjustment_m=0.)
    adjusted = {}
    for step in range(8):
        bad = np.flatnonzero(area2 < 1e-18)
        if not len(bad):
            break
        moved = set()
        for face in faces[bad]:
            # Move an auxiliary vertex off the longest opposing edge. A source
            # endpoint may have zero clearance from the original surface and
            # is deliberately excluded from all candidates.
            p = xyz[face].astype(np.float64)
            edges = np.roll(p, -1, axis=0) - np.roll(p, 1, axis=0)
            lengths = np.linalg.norm(edges, axis=1)
            lengths[face < nv] = 0
            k = int(lengths.argmax())
            vid = int(face[k])
            if lengths[k] == 0:
                raise ValueError('degenerate cap with no movable point off a nonzero edge')
            if vid in moved:
                continue
            edge = edges[k] / lengths[k]
            axis = np.eye(3)[np.argmin(abs(edge))]
            direction = np.cross(edge, axis)
            direction /= np.linalg.norm(direction)
            adjusted.setdefault(vid, xyz[vid].copy())
            xyz[vid] += direction * (1e-6 * (step + 1))
            moved.add(vid)
        area2 = _double_area(xyz, faces)
    if not np.isfinite(area2).all() or (area2 < 1e-18).any():
        raise ValueError('unresolved zero-area generated cap')
    maximum = max(float(np.linalg.norm(xyz[vid] - p)) for vid, p in adjusted.items())
    return dict(initial_zero_area=initial_bad, adjusted_vertices=len(adjusted),
                max_adjustment_m=maximum)


def recess(co, hubs, fans, meta, *, eye=False):
    """Return extended vertices, faces and cap-local provenance (half-open ranges)."""
    if hubs is None or not len(hubs):
        return hubs, fans, meta
    nv = len(co)
    hubs = hubs.copy()
    # Measured on the +X close-up: iris plane x~84 mm; outer fringe x~105 mm.
    # UV, xyz and winding of all original triangles stay unchanged. A loop
    # straddling the window blends back onto its existing fan outside the face.
    v = co[fans[:, :2]]
    x, y, z = v.transpose(2, 0, 1)
    front = (x > .025) & (np.abs(y) < .064) & (np.abs(z - .402) < .055)
    selected = np.ones(len(hubs), dtype=bool) if eye else np.zeros(len(hubs), dtype=bool)
    selected[fans[front.any(axis=1), 2] - nv] = True
    use = selected[fans[:, 2] - nv]
    if not use.any():
        xyz = np.concatenate([co, hubs])
        repair = _repair_zero_area(xyz, fans, nv)
        return xyz[nv:], fans, dict(meta, cap_numeric_repair=repair)
    rim = fans[use]
    a, b, c = rim.T
    # Reuse a single ring vertex at both edges of each simple loop.
    keys = (c[:, None].astype(np.int64) << 32) + rim[:, :2]
    unique, inv, count = np.unique(keys.ravel(), return_inverse=True, return_counts=True)
    if not np.all(count == 2):
        raise ValueError('expected simple loops from boundary_cap')
    vi = (unique & 0xffffffff).astype(np.int32)
    hi = (unique >> 32).astype(np.int32) - nv
    p = co[vi].astype(np.float64)
    x, y, z = p.T
    weight = np.clip(np.minimum.reduce([(x - .015) / .010, (.076 - abs(y)) / .012,
                                         (.067 - abs(z - .402)) / .012]), 0, 1)
    if eye:
        weight.fill(1)
    # Only move a whole hub if all its rim vertices are in the facial window.
    whole = selected.copy()
    whole[hi[weight < 1]] = False
    if eye:
        hubs[whole, 0] = np.minimum(hubs[whole, 0], .048)
    else:
        # The v5 ray attribution found the same long back-fan hub at x=43.84 mm
        # occluding lower-face surfaces as far back as x=34.16 mm. Recess both
        # the ring and its hub behind that shell, including partial facial loops.
        facial_hub = selected & (abs(hubs[:, 1]) < .076) & (abs(hubs[:, 2] - .402) < .067)
        hubs[facial_hub, 0] = np.minimum(hubs[facial_hub, 0], .020)
    # Tiny radial taper avoids collinearity for rim edges parallel to X.
    inner = p + (hubs[hi] - p) * (.025 * (1 - weight) + .0003 * weight)[:, None]
    if eye:
        inner[:, 0] -= weight * np.maximum(0.002, .9 * (x - .055))
    else:
        inner[:, 0] -= weight * np.maximum(0.002, x - .020)
    inner = inner.astype(np.float32)
    ia, ib = (inv.reshape(-1, 2).astype(np.int32) + nv + len(hubs)).T
    walls = np.concatenate([np.column_stack((a, b, ib)), np.column_stack((a, ib, ia)),
                             np.column_stack((ia, ib, c))])
    extra = np.concatenate([hubs, inner])
    xyz = np.concatenate([co, extra])
    normal = fans[~use]
    t = np.concatenate([normal, walls])
    repair = _repair_zero_area(xyz, t, nv)
    extra = xyz[nv:]
    inner = extra[len(hubs):]
    boundary = _check(rim, walls, xyz)
    if boundary != len(rim):
        raise ValueError('collar edge count differs from the source rim')
    n, k = len(normal), len(rim)
    p = xyz[t].astype(np.float64)
    areas = .5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    rec = dict(meta, cap_tris=len(t), link_tris=n + 2*k,
               cap_area=float(areas.sum()), cap_area_max_tri=float(areas.max()),
               collar_loops=int(selected.sum()), collar_rim_edges=boundary,
               collar_actual_back_m=[float((x - inner[:, 0]).min()), float((x - inner[:, 0]).max())],
                collar_inner_x_m=[float(inner[:, 0].min()), float(inner[:, 0].max())],
                collar_check='rim preserved, paired interior edges, no duplicate or zero-area wall faces',
                cap_numeric_repair=repair,
               face_ranges_local={'unchanged_fans': [0, n], 'rim_wall': [n, n+k],
                                  'inner_wall': [n+k, n+2*k], 'back_fan': [n+2*k, n+3*k]})
    # The upstream shift statistic was measured before moving the hubs.
    if 'cap_centre_shift_m' in rec:
        rec['initial_cap_centre_shift_m'] = rec.pop('cap_centre_shift_m')
    return extra, t, rec


def compact_adjacency(tris, nv):
    """Same undirected key, stable ordering and CSR as the shared partitioner.

    Build keys in blocks, derive face id from edge position and release sort
    temporaries before constructing CSR (3*7.8M edge ids on this asset).
    """
    nf = len(tris)
    keys = np.empty((3, nf), dtype=np.int64)
    for j in range(3):
        for start in range(0, nf, 200000):
            sl = slice(start, start + 200000)
            a, b = tris[sl, j], tris[sl, (j+1) % 3]
            keys[j, sl] = np.minimum(a, b).astype(np.int64) * nv + np.maximum(a, b)
    order = np.argsort(keys.ravel(), kind='stable')
    sorted_keys = keys.ravel()[order]
    del keys
    same = sorted_keys[:-1] == sorted_keys[1:]
    del sorted_keys
    order %= nf
    fs = order.astype(np.int32)
    del order
    a, b = fs[:-1][same], fs[1:][same]
    del fs, same
    src = np.concatenate([a, b])
    dst = np.concatenate([b, a])
    del a, b
    ptr = np.empty(nf + 1, dtype=np.int64)
    ptr[0] = 0
    np.cumsum(np.bincount(src, minlength=nf), out=ptr[1:])
    return ptr, dst[np.argsort(src, kind='stable')]
