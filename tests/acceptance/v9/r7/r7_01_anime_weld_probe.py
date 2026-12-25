"""Probe: weld-by-position topology of the Tripo assets.

The inputs are glTF imports: vertices are split along UV seams, so *index* adjacency
shows millions of "open" edges that are geometrically closed. This probe measures
geometric (welded) boundary edges and duplicate surfaces, which is the meaningful
topology metric for these assets.
"""
import numpy as np

R = 'tests/acceptance/runs/v9-r7-01-anime/probe/'


def weld(co, tol):
    q = np.round(co / tol).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    return inv.astype(np.int64)


def edge_counts(tri_w):
    a = np.concatenate([tri_w[:, [0, 1]], tri_w[:, [1, 2]], tri_w[:, [2, 0]]], 0)
    a = np.sort(a, axis=1)
    uniq, inv, cnt = np.unique(a, axis=0, return_inverse=True, return_counts=True)
    return uniq, cnt


for n in ['head', 'body']:
    co = np.load(R + n + '.co.npy').astype(np.float64)
    loopv = np.load(R + n + '.loopv.npy').astype(np.int64)
    tri = loopv.reshape(-1, 3)
    print('=' * 20, n, 'verts', len(co), 'tris', len(tri))
    for tol in (1e-6, 1e-5, 3e-5, 1e-4):
        w = weld(co, tol)
        nw = int(w.max() + 1)
        triw = w[tri]
        # drop degenerate
        deg = (triw[:, 0] == triw[:, 1]) | (triw[:, 1] == triw[:, 2]) | (triw[:, 0] == triw[:, 2])
        triw2 = triw[~deg]
        uniq, cnt = edge_counts(triw2)
        b = int((cnt == 1).sum())
        nm = int((cnt > 2).sum())
        # duplicate triangles (same sorted vertex triple)
        st = np.sort(triw2, axis=1)
        u2, c2 = np.unique(st, axis=0, return_counts=True)
        dup = int((c2 - 1).sum())
        print(f'  tol={tol:g}: welded_verts={nw} degenerate={int(deg.sum())} tris={len(triw2)} '
              f'edges={len(uniq)} boundary={b} nonmanifold={nm} duplicate_tris={dup}')
