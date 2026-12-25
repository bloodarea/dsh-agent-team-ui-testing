"""Probe: how many boundary loops appear when cutting each asset at a z plane.

Uses the dumped .npy arrays (coords, loops, components) - pure numpy, no Blender.
Prints per-candidate-plane: faces deleted, boundary loops (count, sizes), main loop
perimeter / radius / center.
"""
import numpy as np

R = 'tests/acceptance/runs/v9-r7-01-anime/probe/'


def load(n):
    co = np.load(R + n + '.co.npy').astype(np.float64)
    loopv = np.load(R + n + '.loopv.npy').astype(np.int64)
    roots = np.load(R + n + '_components.json.roots.npy').astype(np.int64)
    return co, loopv, roots


def edges_from_loops(loopv):
    tri = loopv.reshape(-1, 3)
    a = np.stack([tri[:, 0], tri[:, 1], tri[:, 2]], 1)
    b = np.stack([tri[:, 1], tri[:, 2], tri[:, 0]], 1)
    e = np.concatenate([a.reshape(-1, 2), b.reshape(-1, 2)], 0)
    e = np.sort(e, axis=1)
    return np.unique(e, axis=0)


def loops_of(mask_v, edges):
    keep = mask_v[edges[:, 0]] & mask_v[edges[:, 1]]
    e = edges[keep]
    return e


def boundary_loops(edges):
    """Edges used by one face only. Build vertex->edges adjacency and walk loops."""
    uniq, inv, cnt = np.unique(edges, axis=0, return_inverse=True, return_counts=True)
    b = uniq[cnt == 1]
    if len(b) == 0:
        return [], b
    adj = {}
    for i, (u, v) in enumerate(b):
        adj.setdefault(int(u), []).append((int(v), i))
        adj.setdefault(int(v), []).append((int(u), i))
    used = np.zeros(len(b), bool)
    loops = []
    for start in range(len(b)):
        if used[start]:
            continue
        u, v = int(b[start][0]), int(b[start][1])
        used[start] = True
        loop = [u, v]
        cur, prev = v, u
        while True:
            nxt = None
            for w, ei in adj.get(cur, []):
                if not used[ei]:
                    nxt = (w, ei)
                    break
            if nxt is None:
                break
            w, ei = nxt
            used[ei] = True
            if w == loop[0]:
                break
            loop.append(w)
            cur = w
        loops.append(loop)
    return loops, b


for n, planes in (('head', [0.195, 0.200, 0.205, 0.210, 0.215, 0.220]),
                  ('body', [0.290, 0.300, 0.310, 0.315, 0.320, 0.325, 0.330])):
    co, loopv, roots = load(n)
    print('=' * 20, n)
    edges = edges_from_loops(loopv)
    z = co[:, 2]
    for zc in planes:
        # keep faces whose all verts are above (head) / below (body) the plane
        tri = loopv.reshape(-1, 3)
        v = co[tri]
        if n == 'head':
            facedelete = (v[:, :, 2] < zc).any(axis=1)
        else:
            facedelete = (v[:, :, 2] > zc).any(axis=1)
        vm = np.zeros(len(co), bool)
        vm[tri[~facedelete].reshape(-1)] = True
        e = loops_of(vm, edges)
        loops, b = boundary_loops(e)
        loops.sort(key=len, reverse=True)
        tops = []
        for lp in loops[:6]:
            c = co[lp]
            per = np.linalg.norm(np.diff(c, axis=0), axis=1).sum() if len(c) > 1 else 0
            tops.append({'n': len(lp), 'z': [round(float(c[:, 2].min()), 3), round(float(c[:, 2].max()), 3)],
                         'c': [round(float(c[:, 0].mean()), 3), round(float(c[:, 1].mean()), 3)],
                         'perim': round(float(per), 3)})
        print(f'z_cut={zc:.3f} del_faces={int(facedelete.sum()):7d} boundary_loops={len(loops)} {tops}')
