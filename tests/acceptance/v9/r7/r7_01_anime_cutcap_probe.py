"""Probe: welded topology + component composition near the head + cut-loop tracing.

Answers, per asset:
 - components that reach the scalp zone (zmax >= 0.42): size, z-range, colour-class mix
 - cut at a plane on the WELDED mesh: how many boundary loops, their sizes / centroid /
   mean radius (this is what a cut-and-cap neck ring would produce)
"""
import json
import sys

import numpy as np

R = 'tests/acceptance/runs/v9-r7-01-anime/probe/'


def load(n):
    co = np.load(R + n + '.co.npy').astype(np.float64)
    cls = np.load(R + n + '_color.cls.npy')
    loopv = np.load(R + n + '.loopv.npy').astype(np.int64)
    return co, cls, loopv.reshape(-1, 3)


def weld(co, tol=1e-6):
    q = np.round(co / tol).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    inv = inv.astype(np.int64)
    # representative coordinates = mean of cluster
    ncl = int(inv.max() + 1)
    wco = np.zeros((ncl, 3))
    cnt = np.bincount(inv, minlength=ncl)
    for k in range(3):
        wco[:, k] = np.bincount(inv, weights=co[:, k], minlength=ncl) / np.maximum(cnt, 1)
    return inv, wco, cnt


def comps(nv, tri):
    parent = np.arange(nv, dtype=np.int64)

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    a = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]], 0)
    for u, v in a:
        ru, rv = find(u), find(v)
        if ru != rv:
            if ru < rv:
                parent[rv] = ru
            else:
                parent[ru] = rv
    return np.array([find(i) for i in range(nv)], dtype=np.int64)


def trace_loops(boundary_edges):
    """boundary_edges: (n,2) vertex pairs (welded ids). Returns list of vertex loops."""
    adj = {}
    for i, (u, v) in enumerate(boundary_edges):
        adj.setdefault(int(u), []).append((int(v), i))
        adj.setdefault(int(v), []).append((int(u), i))
    used = np.zeros(len(boundary_edges), bool)
    loops = []
    for start in range(len(boundary_edges)):
        if used[start]:
            continue
        u, v = int(boundary_edges[start][0]), int(boundary_edges[start][1])
        used[start] = True
        loop = [u, v]
        cur, prev = v, u
        closed = False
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
            if w == u:
                closed = True
                break
            loop.append(w)
            cur = w
        loops.append({"verts": loop, "closed": closed})
    return loops


def analyse(n, cut_z):
    co, cls, tri = load(n)
    inv, wco, cnt = weld(co)
    triw = inv[tri]
    deg = (triw[:, 0] == triw[:, 1]) | (triw[:, 1] == triw[:, 2]) | (triw[:, 0] == triw[:, 2])
    triw = triw[~deg]
    nv = len(wco)
    print('=' * 22, n, 'welded verts', nv, 'tris', len(triw))

    # colour class per welded vertex (majority)
    clw = np.zeros((nv, 4), np.int64)
    for k in range(4):
        clw[:, k] = np.bincount(inv[cls == k], minlength=nv)
    root = comps(nv, triw)
    order_roots, csize = np.unique(root, return_counts=True)
    zmin = np.full(len(order_roots), 1e9); zmax = np.full(len(order_roots), -1e9)
    np.minimum.at(zmin, root, wco[:, 2]); np.maximum.at(zmax, root, wco[:, 2])
    # component class totals
    ncomp = len(order_roots)
    cmap = {int(r): i for i, r in enumerate(order_roots)}
    ci = np.array([cmap[int(r)] for r in root], dtype=np.int64)
    ccl = np.zeros((ncomp, 4), np.int64)
    for k in range(4):
        ccl[:, k] = np.bincount(ci, weights=clw[:, k], minlength=ncomp).astype(np.int64)

    scalp = [i for i in range(ncomp) if zmax[i] >= 0.42]
    scalp.sort(key=lambda i: -csize[i])
    print('  components reaching z>=0.42: %d ; total verts %d' % (len(scalp), int(sum(csize[i] for i in scalp))))
    for i in scalp[:20]:
        dom = int(np.argmax(ccl[i]))
        print(f'    c{i:4d} n={csize[i]:7d} z[{zmin[i]:+.3f},{zmax[i]:+.3f}] cls(hair/skin/cloth/unk)={ccl[i].tolist()} dom={dom}')
    allz = np.array([zmin[i] for i in range(ncomp)])
    print('  components entirely above z=%.3f: %d (verts %d)' % (cut_z, int((allz >= cut_z).sum()),
          int(sum(csize[i] for i in range(ncomp) if zmin[i] >= cut_z))))

    # cut at plane, keep above
    keepv = wco[:, 2] >= cut_z
    keepf = keepv[triw].all(axis=1)
    tri2 = triw[keepf]
    keepv2 = np.zeros(nv, bool)
    keepv2[tri2.reshape(-1)] = True
    e = np.concatenate([tri2[:, [0, 1]], tri2[:, [1, 2]], tri2[:, [2, 0]]], 0)
    e = np.sort(e, axis=1)
    uniq, ecnt = np.unique(e, axis=0, return_counts=True)
    b = uniq[ecnt == 1]
    loops = trace_loops(b)
    loops.sort(key=lambda L: -len(L['verts']))
    print(f'  cut at z={cut_z}: kept tris={len(tri2)} boundary_edges={len(b)} loops={len(loops)}')
    for L in loops[:8]:
        c = wco[L['verts']]
        r = np.linalg.norm(c[:, :2] - c[:, :2].mean(0), axis=1)
        per = np.linalg.norm(np.diff(c, axis=0), axis=1).sum()
        print(f'    loop n={len(L["verts"]):5d} closed={L["closed"]} zmean={c[:,2].mean():+.4f} '
              f'centre=({c[:,0].mean():+.4f},{c[:,1].mean():+.4f}) r_mean={r.mean():.4f} perim={per:.4f}')
    return len(loops)


for n, zc in (('head', 0.2232), ('body', 0.3303)):
    analyse(n, zc)
sys.stdout.flush()
