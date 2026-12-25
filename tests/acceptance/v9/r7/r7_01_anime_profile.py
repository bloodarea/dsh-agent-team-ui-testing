import numpy as np

R = 'tests/acceptance/runs/v9-r7-01-anime/probe/'


def profile(n):
    co = np.load(R + n + '.co.npy').astype(np.float64)
    cls = np.load(R + n + '_color.cls.npy')
    z = co[:, 2]
    skin = cls == 1
    # mid sagittal plane: median y of skin in the upper head region
    ym = float(np.median(co[skin & (z > 0.34) & (z < 0.42), 1]))
    band = skin & (np.abs(co[:, 1] - ym) < 0.010)
    rows = []
    for z0 in np.arange(0.10, 0.48, 0.002):
        m = band & (z >= z0) & (z < z0 + 0.002)
        if m.sum() == 0:
            continue
        c = co[m]
        rows.append((z0, int(m.sum()), float(c[:, 0].max()), float(c[:, 0].min())))
    return co, cls, ym, rows


for n in ['head', 'body']:
    co, cls, ym, rows = profile(n)
    print('====', n, 'ym', round(ym, 4))
    print('  z      n     xmax   xmin')
    for z0, c, xmx, xmn in rows:
        print(f'  {z0:.3f} {c:5d} {xmx:+.4f} {xmn:+.4f}')
