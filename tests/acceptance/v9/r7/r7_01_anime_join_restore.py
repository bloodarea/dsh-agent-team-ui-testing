"""Prepare a surgical v3 patch from join_probe's v3, raw and body extracts (python -B).

The v3 orange-hair cut also severed the sunflower. Restore an entire source patch
bounded by identical edges, not individual dislocated vertices. The neck is a
second, disjoint cut: trace both oriented rims rather than sorting their vertices
by angle (the latter skips local reversals). Produce global v3 index edits only.
"""
import json
import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree


def edges(t):
    return np.vstack([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])


def rim(t):
    e = edges(t)
    _, i, n = np.unique(np.sort(e, axis=1), axis=0, return_index=True, return_counts=True)
    assert n.max() == 2
    return e[i[n == 1]]


def region(m):
    x, y, z = m['co'].T
    return ((x > .062) & (np.abs(y) < .025) & (z > .291) & (z < .333))[m['tri']].all(1)


def ring(keep, border):
    # Read winding from surviving triangles, not the inverted bridge being removed.
    candidates = edges(keep[np.isin(keep, border).sum(1) >= 2])
    pairs = set(map(tuple, np.sort(border, axis=1)))
    rr = [(a, b) for a, b in candidates if (min(a, b), max(a, b)) in pairs]
    nxt = dict(rr)
    assert len(nxt) == len(rr) == len(set(nxt.values()))
    cycle = [min(nxt)]
    while len(cycle) < len(rr):
        cycle.append(nxt[cycle[-1]])
    assert len(set(cycle)) == len(rr) and nxt[cycle[-1]] == cycle[0]
    return np.array(cycle)


AXIS = np.array([.04918, -.00061])


def azimuth(p):
    x, y = (p[:, :2] - AXIS).T
    return np.arctan2(y, x)


def fair(p, z):
    # Keep the original section, removing short-frequency folding on the cut only.
    p = p.copy()
    for _ in range(3):
        p = .5 * p + .25 * (np.roll(p, 1, 0) + np.roll(p, -1, 0))
    p[:, 2] = .2 * p[:, 2] + .8 * z
    return p


def bridge(lower, upper, co):
    # Start both loops at the same meridian and take the next angular midpoint.
    rings = []
    for r in [lower, upper]:
        r = np.roll(r, -np.argmin(np.abs(azimuth(co[r]))))
        a = np.unwrap(azimuth(co[r]))
        a = np.r_[a, a[0] + 2 * np.pi]
        assert np.all(np.diff(a) > 0), np.diff(a).min()
        rings.append((np.r_[r, r[0]], .5 * (a[1:] + a[:-1])))
    (l, la), (u, ua) = rings
    i = j = 0
    tri = []
    while i < len(la) or j < len(ua):
        if j == len(ua) or (i < len(la) and la[i] <= ua[j]):
            tri.append((l[i], l[i + 1], u[j]))
            i += 1
        else:
            tri.append((l[i], u[j + 1], u[j]))
            j += 1
    return np.array(tri)


def inward(p):
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    return int(((n[:, :2] * (p.mean(1)[:, :2] - AXIS)).sum(1) < 0).sum())


def main(folder, out):
    v, raw, b = [dict(np.load(folder / (k + '.npz'))) for k in ['v3', 'raw', 'body']]
    assert v['fid'].max() == 7768037 and v['culling'].all()
    t, co = v['tri'], v['co'].astype(float)
    old, source = region(v), region(b)
    # Source vertices at UV splits coincide. Merge their indices, not their loop UVs.
    src, st = np.unique(b['co'][b['tri'][source]].reshape(-1, 3), axis=0, return_inverse=True)
    st = st.reshape(-1, 3)
    rb, rv = rim(st), rim(t[old])
    v_lookup = {tuple(co[k]): k for k in np.unique(rv)}
    boundary = np.unique(rb)
    shared = np.array([v_lookup[tuple(src[k])] for k in boundary])
    map_b = np.full(len(src), -1)
    map_b[boundary] = shared
    assert set(map(tuple, map_b[rb])) == set(map(tuple, rv)) and len(rv) == 406
    # Negative ids denote new points in the appended source block.
    inside = map_b < 0
    map_b[inside] = -1 - np.arange(inside.sum())
    brooch = map_b[st]
    vo = np.unique(t[old])
    d, _ = cKDTree(b['co']).query(co[vo])
    dr, _ = cKDTree(raw['co']).query(co[vo])
    stats = dict(source=str(b['src']), original=str(v['src']),
                 broochFacesV3=int(old.sum()), broochFacesRestored=len(st),
                 broochHairTaggedV3=int(v['hair'][old].sum()),
                 broochHairTaggedRaw=int(raw['hair'][region(raw)].sum()),
                 matchesOrientedRimEdges=len(rv), displaced500umVsBody=int((abs(d - .0005) < 1e-7).sum()),
                 changedVerticesVsRaw=int((dr > 1e-6).sum()), maxDistanceVsRaw=float(dr.max()))
    # The final block in this SHA-pinned mesh includes zipper + repair fans.
    seam = v['fid'] >= 7767469
    rs = rim(t[seam])
    lower, upper = [ring(t[~seam & (v['mat'] == k)], rs) for k in [0, 1]]
    assert len(lower) == 245 and len(upper) == 300
    stats.update(oldBridgeFaces=int(seam.sum()), oldBridgeInward=inward(co[t[seam]]),
                 materialCulling=v['culling'].tolist())
    co[lower] = fair(co[lower], .3377)
    co[upper] = fair(co[upper], .34035)
    new = bridge(lower[::-1], upper, co)
    assert set(map(tuple, np.sort(rim(new), axis=1))) == set(map(tuple, np.sort(rs, axis=1)))
    assert inward(co[new]) == 0
    move = np.r_[lower, upper]
    stats.update(newBridgeFaces=len(new), newBridgeInward=inward(co[new]),
                 maxRimMoveMM=float(np.linalg.norm(co[move] - v['co'][move], axis=1).max() * 1000))
    # Keep the previous white cloth atlas region, using a continuous cylindrical chart.
    a = np.unwrap(azimuth(co[new.ravel()]).reshape(-1, 3), axis=1)
    uv = np.stack([.495 + .009 * a, .271 + 12 * (co[new, 2] - .339)], axis=2)
    assert np.all(uv.min((0, 1)) > np.array([1875, 979]) / 4096)
    assert np.all(uv.max((0, 1)) < np.array([2188, 1292]) / 4096)
    # Assert that the replacement preserves each boundary, including edge direction.
    erase = old | seam
    new_t = np.vstack([brooch, new])
    local = np.isin(t, np.unique(t[erase])).any(1) & ~erase
    check = np.vstack([t[local], new_t])
    assert set(map(tuple, rim(check))) == set(map(tuple, rim(t[local | erase])))
    oriented = edges(check)
    assert len(np.unique(oriented, axis=0)) == len(oriented)
    extinct = np.setdiff1d(np.unique(t[erase]), np.unique(t[~erase]))
    assert not np.isin(new_t, extinct).any()
    print(json.dumps(stats, indent=2))
    with out.open('xb') as fp:
        np.savez(fp, erase=v['fid'][erase], drop=v['vid'][extinct], move=v['vid'][move],
                 moved=co[move], append=src[inside], faces=np.where(new_t >= 0, v['vid'][new_t], new_t),
                 uv=np.vstack([b['uv'][source], uv]), stats=json.dumps(stats))


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:]))
