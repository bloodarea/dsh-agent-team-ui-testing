"""Probe: per-component class composition, open-edge counts, and which component holds
the face/neck (for cutting per-component instead of a global plane)."""
import numpy as np

R = 'tests/acceptance/runs/v9-r7-01-anime/probe/'


def load(n):
    co = np.load(R + n + '.co.npy').astype(np.float64)
    cls = np.load(R + n + '_color.cls.npy')
    loopv = np.load(R + n + '.loopv.npy').astype(np.int64)
    roots = np.load(R + n + '_components.json.roots.npy').astype(np.int64)
    return co, cls, loopv, roots


def edges_from_loops(loopv):
    tri = loopv.reshape(-1, 3)
    a = np.stack([tri[:, 0], tri[:, 1], tri[:, 2]], 1)
    b = np.stack([tri[:, 1], tri[:, 2], tri[:, 0]], 1)
    e = np.concatenate([a.reshape(-1, 2), b.reshape(-1, 2)], 0)
    return np.sort(e, axis=1)


for n in ['head', 'body']:
    co, cls, loopv, roots = load(n)
    z = co[:, 2]
    print('=' * 22, n, 'verts', len(co))
    e = edges_from_loops(loopv)
    uniq, cnt = np.unique(e, axis=0, return_counts=True)
    print('  edges', len(uniq), 'boundary(count==1)', int((cnt == 1).sum()), 'nonmanifold(>2)', int((cnt > 2).sum()))

    # find components: aggregate class counts & z ranges via bincount on roots ids
    uniq_roots, inv = np.unique(roots, return_inverse=True)
    ncomp = len(uniq_roots)
    print('  components', ncomp)
    # map to dense idx
    sizes = np.bincount(inv)
    zmin = np.full(ncomp, 1e9); zmax = np.full(ncomp, -1e9)
    np.minimum.at(zmin, inv, z); np.maximum.at(zmax, inv, z)
    cl = np.zeros((ncomp, 4), np.int64)
    for k in range(4):
        m = cls == k
        cl[:, k] = np.bincount(inv[m], minlength=ncomp)
    order = np.argsort(-sizes)
    # component holding the nose tip: largest x near z in [0.33,0.40]
    if n == 'head':
        m = (z > 0.33) & (z < 0.40) & (np.abs(co[:, 1] - 0.016) < 0.01)
        idx = np.argmax(co[m, 0])
        nose = np.where(m)[0][idx]
    else:
        m = (z > 0.36) & (z < 0.42) & (np.abs(co[:, 1] - 0.004) < 0.01)
        idx = np.argmax(co[m, 0])
        nose = np.where(m)[0][idx]
    print('  nose-ish vertex', co[nose].round(4), 'comp', int(inv[nose]), 'size', int(sizes[inv[nose]]),
          'z', [round(float(zmin[inv[nose]]), 3), round(float(zmax[inv[nose]]), 3)],
          'classes', cl[inv[nose]].tolist())
    print('  top components (size, z-range, classes skin/hair/cloth/unknown):')
    for k in order[:14]:
        print(f'   comp {k:5d} n={sizes[k]:7d} z[{zmin[k]:+.3f},{zmax[k]:+.3f}] cls={cl[k].tolist()}')
    # biggest component whose z range spans below 0.20 and above 0.30 (the skin body)
    span = [k for k in range(ncomp) if zmin[k] < 0.20 and zmax[k] > 0.30]
    span.sort(key=lambda k: -sizes[k])
    print('  components spanning z<0.20 and z>0.30:', [(int(k), int(sizes[k]), round(float(zmin[k]), 2), round(float(zmax[k]), 2)) for k in span[:8]])
    span2 = [k for k in range(ncomp) if zmin[k] < 0.25 and zmax[k] > 0.42]
    span2.sort(key=lambda k: -sizes[k])
    print('  components spanning z<0.25 and z>0.42:', [(int(k), int(sizes[k]), round(float(zmin[k]), 2), round(float(zmax[k]), 2)) for k in span2[:8]])
