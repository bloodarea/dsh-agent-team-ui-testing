"""Offline probe of the cut rule: boundary loops produced by (plane OR hair shells)."""
import numpy as np

R = 'tests/acceptance/runs/v9-r7-01-anime/probe/'


def load(n):
    co = np.load(R + n + '.co.npy').astype(np.float64)
    cls = np.load(R + n + '_color.cls.npy')
    loopv = np.load(R + n + '.loopv.npy').astype(np.int64).reshape(-1, 3)
    return co, cls, loopv


def weld(co, tol=1e-6):
    q = np.round(co / tol).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    inv = inv.astype(np.int64)
    ncl = int(inv.max() + 1)
    cnt = np.bincount(inv, minlength=ncl).astype(np.float64)
    wco = np.stack([np.bincount(inv, weights=co[:, k], minlength=ncl) / np.maximum(cnt, 1) for k in range(3)], 1)
    return inv, wco


def hair_shells(fcls, triw, min_faces, min_zmax, wco):
    is_hair = (fcls == 2).all(1)
    idx = np.nonzero(is_hair)[0]
    if not len(idx):
        return np.zeros(len(triw), bool)
    pos = -np.ones(len(fcls), np.int64); pos[idx] = np.arange(len(idx))
    parent = np.arange(len(idx), dtype=np.int64)

    def find(a):
        root = a
        while parent[root] != root:
            root = parent[root]
        while parent[a] != root:
            parent[a], a = root, parent[a]
        return root
    first = {}
    sub = triw[idx]
    for k in range(len(idx)):
        a, b, c = sub[k]
        for u, v in ((a, b), (b, c), (c, a)):
            key = (u, v) if u < v else (v, u)
            j = first.get(key)
            if j is None:
                first[key] = k
            else:
                ru, rv = find(j), find(k)
                if ru != rv:
                    parent[max(ru, rv)] = min(ru, rv)
    roots = np.array([find(i) for i in range(len(idx))], dtype=np.int64)
    uniq, inv = np.unique(roots, return_inverse=True)
    zmax = np.full(len(uniq), -1e9)
    for k in range(len(uniq)):
        m = inv == k
        zmax[k] = wco[sub[m]].max()
    size = np.bincount(inv)
    keep = (size >= min_faces) & (zmax >= min_zmax)
    print(f'    shells={len(uniq)} kept={int(keep.sum())} kept_faces={int(size[keep].sum())}')
    out = np.zeros(len(triw), bool)
    m = keep[inv]
    out[idx[m]] = True
    return out


def trace(tri2, wco):
    e = np.sort(np.concatenate([tri2[:, [0, 1]], tri2[:, [1, 2]], tri2[:, [2, 0]]], 0), 1)
    uniq, cnt = np.unique(e, axis=0, return_counts=True)
    b = uniq[cnt == 1]
    adj = {}
    for i, (u, v) in enumerate(b):
        adj.setdefault(int(u), []).append((int(v), i))
        adj.setdefault(int(v), []).append((int(u), i))
    used = np.zeros(len(b), bool)
    loops = []
    for s in range(len(b)):
        if used[s]:
            continue
        used[s] = True
        u, v = int(b[s][0]), int(b[s][1])
        loop = [u, v]
        cur, firstv = v, u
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
            if w == firstv:
                break
            loop.append(w)
            cur = w
        loops.append(loop)
    return loops


for n, cut in (('head', 0.2505), ('body', 0.3285)):
    co, cls, tri = load(n)
    inv, wco = weld(co)
    triw = inv[tri]
    nvw = len(wco)
    wv = np.zeros((nvw, 4), np.int64)
    for k in range(4):
        wv[:, k] = np.bincount(inv[cls == k], minlength=nvw)
    wcls = np.argmax(wv, 1)
    fcls = wcls[triw]
    print('==', n, 'cut', cut)
    kept_hair = hair_shells(fcls, triw, 500, 0.30, wco)
    zmin_f = wco[triw][:, :, 2].min(1)
    if n == 'head':
        keep = (zmin_f >= cut) | kept_hair
    else:
        skin_maj = (fcls == 1).sum(1) >= 2
        keep = ~((zmin_f > 0.3355) | kept_hair | (skin_maj & (zmin_f > cut)))
    tri2 = triw[keep]
    print('   kept tris', len(tri2), 'deleted', int((~keep).sum()))
    loops = trace(tri2, wco)
    loops.sort(key=lambda L: -len(L))
    print('   boundary loops', len(loops))
    for L in loops[:10]:
        c = wco[L]
        print(f'     n={len(L):5d} z={c[:,2].mean():+.4f} centre=({c[:,0].mean():+.4f},{c[:,1].mean():+.4f}) '
              f'r={np.linalg.norm(c[:,:2]-c[:,:2].mean(0),axis=1).mean():.4f}')
