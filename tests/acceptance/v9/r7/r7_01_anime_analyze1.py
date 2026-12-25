import numpy as np

R = 'tests/acceptance/runs/v9-r7-01-anime/probe/'
for n in ['head', 'body']:
    co = np.load(R + n + '.co.npy').astype(np.float64)
    cls = np.load(R + n + '_color.cls.npy')
    print('=' * 20, n, co.shape)
    z = co[:, 2]
    skin = cls == 1
    hair = cls == 2
    cloth = cls == 3
    print('overall bbox', co.min(0).round(4), co.max(0).round(4))
    print('z bins 0.24..0.46 step .01 : skin_n skin_y[y0,y1,w,cy] skin_x[x0,x1] | all_y_w all_x[0,1]')
    for z0 in np.arange(0.24, 0.46, 0.01):
        m = (z >= z0) & (z < z0 + 0.01)
        ms = m & skin
        if ms.sum() == 0:
            continue
        s = co[ms]
        a = co[m]
        print(f"z={z0:.2f} n={int(ms.sum()):6d} sy=[{s[:,1].min():+.3f},{s[:,1].max():+.3f}] w={s[:,1].max()-s[:,1].min():.3f} cy={s[:,1].mean():+.3f} sx=[{s[:,0].min():+.3f},{s[:,0].max():+.3f}] | ay=[{a[:,1].min():+.3f},{a[:,1].max():+.3f}] ax=[{a[:,0].min():+.3f},{a[:,0].max():+.3f}]")

    # skin central band (|y-cy|<0.02): max x vs z to find chin
    cy_all = co[skin & (z > 0.30) & (z < 0.42)][:, 1].mean()
    print('cy(skin 0.30-0.42)=', round(cy_all, 4))
    print('z  maxx_skin_center  minx  (center |y-cy|<0.02), and skin ymax')
    for z0 in np.arange(0.24, 0.46, 0.005):
        m = (z >= z0) & (z < z0 + 0.005) & skin
        mc = m & (np.abs(co[:, 1] - cy_all) < 0.02)
        if mc.sum() == 0:
            continue
        print(f"{z0:.3f} maxx={co[mc,0].max():+.3f} minx={co[mc,0].min():+.3f} n={int(mc.sum()):5d}")
