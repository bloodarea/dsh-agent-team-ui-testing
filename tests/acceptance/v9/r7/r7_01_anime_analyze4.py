import numpy as np

R = 'tests/acceptance/runs/v9-r7-01-anime/probe/'


def load(n):
    co = np.load(R + n + '.co.npy').astype(np.float64)
    cls = np.load(R + n + '_color.cls.npy')
    return co, cls


W = {'head': (0.235, 0.42), 'body': (0.31, 0.44)}
for n in ['head', 'body']:
    co, cls = load(n)
    z = co[:, 2]
    skin = cls == 1
    lo, hi = W[n]
    zone = (z >= lo) & (z <= hi)
    ym = float(np.median(co[skin & zone, 1]))
    print('====', n, 'y_mid', round(ym, 4), 'zone', lo, hi)

    # chin: midline skin lowest z with front x>0.05
    mc = skin & (np.abs(co[:, 1] - ym) < 0.012) & (co[:, 0] > 0.05) & zone
    cs = co[mc]
    i = np.argmin(cs[:, 2])
    zc = cs[i, 2]
    print('  chin:', cs[i].round(4), 'z', round(float(zc), 4))

    # ear: lateralmost skin in [zc, zc+0.055]
    me = skin & (z >= zc) & (z <= zc + 0.055) & (co[:, 0] > 0.03) & (z < hi)
    ce = co[me]
    il = np.argmax(ce[:, 1] - ym); ir = np.argmin(ce[:, 1] - ym)
    print('  earL:', ce[il].round(4), ' earR:', ce[ir].round(4))

    # shoulder: lateralmost skin in z band 30% below chin..chin
    ms = skin & (z >= zc - 0.04) & (z < zc - 0.012) & (co[:, 0] > 0.0)
    csh = co[ms]
    jl = np.argmax(csh[:, 1] - ym); jr = np.argmin(csh[:, 1] - ym)
    print('  shoulder band [zc-0.04, zc-0.012]: n', len(csh), 'L', csh[jl].round(4), 'R', csh[jr].round(4))

    # neck: midline skin column |y-ym|<0.025, z in [zc-0.12, zc]
    mn = skin & (np.abs(co[:, 1] - ym) < 0.025) & (z < zc) & (z > zc - 0.12)
    cn = co[mn]
    print('  neck col zmin', round(float(cn[:, 2].min()), 4), 'zmax', round(float(cn[:, 2].max()), 4), 'n', len(cn))
    for z0 in np.arange(cn[:, 2].min(), zc + 1e-6, 0.006):
        mm = mn & (z >= z0) & (z < z0 + 0.006)
        if mm.sum() == 0:
            continue
        c = co[mm]
        print(f'   z {z0:.3f}: n={int(mm.sum()):4d} x[{c[:,0].min():+.3f},{c[:,0].max():+.3f}] y[{c[:,1].min():+.3f},{c[:,1].max():+.3f}] w={c[:,1].max()-c[:,1].min():.3f}')

    # cloth collar band around neck (body)
    cloth = cls == 3
    mcl = cloth & (np.abs(co[:, 1] - ym) < 0.06) & (z > zc - 0.13) & (z < zc + 0.02)
    if mcl.sum():
        c = co[mcl]
        print('  collar cloth in neck zone: n', int(mcl.sum()), 'z', round(float(c[:,2].min()),4), round(float(c[:,2].max()),4), 'x', round(float(c[:,0].min()),3), round(float(c[:,0].max()),3))
        for z0 in np.arange(zc - 0.10, zc + 0.02, 0.01):
            mm = mcl & (z >= z0) & (z < z0 + 0.01)
            if mm.sum():
                cc = co[mm]
                print(f'    cloth z {z0:.3f} n={int(mm.sum()):5d} x[{cc[:,0].min():+.3f},{cc[:,0].max():+.3f}] y[{cc[:,1].min():+.3f},{cc[:,1].max():+.3f}]')
