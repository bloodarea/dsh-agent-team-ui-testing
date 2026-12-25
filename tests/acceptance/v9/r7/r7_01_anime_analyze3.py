import numpy as np

R = 'tests/acceptance/runs/v9-r7-01-anime/probe/'


def load(n):
    co = np.load(R + n + '.co.npy').astype(np.float64)
    cls = np.load(R + n + '_color.cls.npy')
    return co, cls


for n in ['head', 'body']:
    co, cls = load(n)
    z = co[:, 2]
    skin = cls == 1
    # mid sagittal y: median of skin in z 0.30..0.42 (head zone)
    mzone = skin & (z > 0.30) & (z < 0.42)
    ym = float(np.median(co[mzone, 1]))
    print('====', n, 'y_mid', round(ym, 4), 'n', mzone.sum())
    # chin: skin verts with |y-ym|<0.012; lowest z where skin still present in front (x>0.05)
    mc = skin & (np.abs(co[:, 1] - ym) < 0.012) & (co[:, 0] > 0.05) & (z > 0.20)
    cs = co[mc]
    i = np.argmin(cs[:, 2])
    print('  chin candidate (lowest midline skin):', cs[i].round(4), ' z', round(cs[i, 2], 4))
    # also frontmost x profile near chin rows
    zc = cs[i, 2]
    # lateralmost skin in ear band z in [zc, zc+0.06], x>0.03
    me = skin & (z >= zc) & (z <= zc + 0.06) & (z > 0.20)
    ce = co[me]
    il = np.argmax(ce[:, 1]); ir = np.argmin(ce[:, 1])
    print('  ear L(max y):', ce[il].round(4), ' ear R(min y):', ce[ir].round(4))
    # z profile of lateral max over skin by 0.005 bins
    print('  lateral max |y-ym| per z:')
    for z0 in np.arange(zc - 0.01, zc + 0.13, 0.01):
        mm = skin & (z >= z0) & (z < z0 + 0.01) & (z > 0.20)
        if mm.sum() < 20:
            continue
        yy = co[mm, 1] - ym
        j = np.argmax(np.abs(yy))
        print(f'   z~{z0+0.005:.3f} n={int(mm.sum()):5d} max|y|={abs(yy[j]):.4f} at y={co[mm][j,1]:+.4f} x={co[mm][j,0]:+.4f}  xmax={co[mm,0].max():+.3f} xmin={co[mm,0].min():+.3f}')
    # neck base: lowest z of neck column (skin within |y-ym|<0.02)
    mn = skin & (np.abs(co[:, 1] - ym) < 0.02) & (z < zc)
    cn = co[mn]
    print('  neck col: zmin', round(cn[:, 2].min(), 4), 'zmax', round(cn[:, 2].max(), 4), 'n', len(cn))
    # per z slice of neck column: width, x range
    for z0 in np.arange(cn[:, 2].min(), zc + 0.01, 0.006):
        mm = mn & (z >= z0) & (z < z0 + 0.006)
        if mm.sum() == 0:
            continue
        c = co[mm]
        print(f'   neck z {z0:.3f}: n={int(mm.sum()):4d} x[{c[:,0].min():+.3f},{c[:,0].max():+.3f}] y[{c[:,1].min():+.3f},{c[:,1].max():+.3f}] w={c[:,1].max()-c[:,1].min():.3f}')
