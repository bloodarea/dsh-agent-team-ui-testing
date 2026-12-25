import numpy as np

R = 'tests/acceptance/runs/v9-r7-01-anime/probe/'
for n in ['head', 'body']:
    co = np.load(R + n + '.co.npy').astype(np.float64)
    cls = np.load(R + n + '_color.cls.npy')
    z = co[:, 2]
    skin = cls == 1
    hair = cls == 2
    cloth = cls == 3
    ym = float(np.median(co[skin & (z > 0.34) & (z < 0.42), 1]))
    band = np.abs(co[:, 1] - ym) < 0.012
    print('====', n, 'ym', round(ym, 4))
    print('   z     skinMaxX  n | hairMaxX n | clothMaxX n')
    for z0 in np.arange(0.16, 0.46, 0.01):
        m = (z >= z0) & (z < z0 + 0.01)
        ms = m & skin & band
        mh = m & hair & band
        mc = m & cloth & band
        s = f"{co[ms,0].max():+.4f} {int(ms.sum()):5d}" if ms.sum() else '   --      0'
        h = f"{co[mh,0].max():+.4f} {int(mh.sum()):5d}" if mh.sum() else '   --      0'
        c = f"{co[mc,0].max():+.4f} {int(mc.sum()):5d}" if mc.sum() else '   --      0'
        print(f'  {z0:.2f}  {s} | {h} | {c}')
