import numpy as np

R = 'tests/acceptance/runs/v9-r7-01-anime/probe/'
for n in ['head', 'body']:
    co = np.load(R + n + '.co.npy').astype(np.float64)
    cls = np.load(R + n + '_color.cls.npy')
    z = co[:, 2]
    skin = cls == 1
    ym = float(np.median(co[skin & (z > 0.33) & (z < 0.42), 1]))
    print('==', n, 'ym', round(ym, 4))
    for bw in (0.012, 0.02):
        print('  band', bw)
        for z0 in np.arange(0.18, 0.40, 0.004):
            m = skin & (np.abs(co[:, 1] - ym) < bw) & (z >= z0) & (z < z0 + 0.004)
            if m.sum() < 3:
                continue
            print(f'   z {z0:.3f} n={int(m.sum()):5d} xmax={co[m,0].max():+.4f} xmin={co[m,0].min():+.4f}')
