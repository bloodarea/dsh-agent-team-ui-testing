import numpy as np

R = 'tests/acceptance/runs/v9-r7-01-anime/probe/'
for n in ['head', 'body']:
    co = np.load(R + n + '.co.npy').astype(np.float64)
    cls = np.load(R + n + '_color.cls.npy')
    z = co[:, 2]
    skin = cls == 1
    print('=' * 25, n)
    # skin verts with x > 0.09 (front face surface): z range
    m = skin & (co[:, 0] > 0.09)
    print('skin front(x>0.09): zmin %.4f zmax %.4f n %d' % (z[m].min(), z[m].max(), m.sum()))
    m2 = skin & (co[:, 0] > 0.10)
    print('skin front(x>0.10): zmin %.4f zmax %.4f n %d' % (z[m2].min(), z[m2].max(), m2.sum()))

    # neck band: skin, x in [0.005,0.09], |y-yc| < 0.06
    yc = 0.015 if n == 'head' else 0.0
    for z0 in np.arange(0.20, 0.36, 0.004):
        mm = (z >= z0) & (z < z0 + 0.004) & skin
        if mm.sum() == 0:
            continue
        c = co[mm]
        # central cluster only
        cc = c[(np.abs(c[:, 1] - yc) < 0.06)]
        print(f"z {z0:.3f}: n={len(cc):5d} x[{cc[:,0].min():+.3f},{cc[:,0].max():+.3f}] y[{cc[:,1].min():+.3f},{cc[:,1].max():+.3f}] yc={cc[:,1].mean():+.3f} w={cc[:,1].max()-cc[:,1].min():.3f}")
