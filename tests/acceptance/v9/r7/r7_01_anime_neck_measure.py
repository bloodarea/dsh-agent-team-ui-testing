"""R7-01 anime: neck-axis and radial-extent measurement around the neck cylinder.

Read-only numpy analysis over dumped coordinates.
"""
import json
import sys

import numpy as np

R = 'tests/acceptance/runs/v9-r7-01-anime/probe/'

out = {}
for n in ['head', 'body']:
    co = np.load(R + n + '.co.npy').astype(np.float64)
    cls = np.load(R + n + '_color.cls.npy')
    z = co[:, 2]
    skin = cls == 1
    # find head skin blob: skin verts above z=0.30 (both assets have head there)
    m = skin & (z > 0.32) & (z < 0.40)
    cx = float(np.median(co[m, 0]))
    cy = float(np.median(co[m, 1]))
    # neck axis: skin verts in narrow tube z 0.26..0.30
    mt = skin & (z > 0.26) & (z < 0.30) & (np.hypot(co[:, 0] - cx, co[:, 1] - cy) < 0.09)
    ax = float(np.median(co[mt, 0]))
    ay = float(np.median(co[mt, 1]))
    rows = []
    for z0 in np.arange(0.14, 0.40, 0.004):
        mm = (z >= z0) & (z < z0 + 0.004)
        c = co[mm]
        r = np.hypot(c[:, 0] - ax, c[:, 1] - ay)
        keep = r < 0.10
        if keep.sum() < 10:
            continue
        c2 = c[keep]
        r2 = r[keep]
        rows.append({
            "z": round(float(z0), 3), "n": int(keep.sum()),
            "r_max": round(float(r2.max()), 4), "r_p95": round(float(np.percentile(r2, 95)), 4),
            "r_p50": round(float(np.percentile(r2, 50)), 4),
            "x": [round(float(c2[:, 0].min()), 4), round(float(c2[:, 0].max()), 4)],
            "y": [round(float(c2[:, 1].min()), 4), round(float(c2[:, 1].max()), 4)],
        })
    out[n] = {"head_center": [round(cx, 4), round(cy, 4)], "neck_axis": [round(ax, 4), round(ay, 4)], "rows": rows}
    print('====', n, 'head_center', out[n]['head_center'], 'neck_axis', out[n]['neck_axis'])
    print('   z      n   rmax   rp95   rp50    x-range            y-range')
    for r in rows:
        print(f"  {r['z']:.3f} {r['n']:5d} {r['r_max']:.4f} {r['r_p95']:.4f} {r['r_p50']:.4f}  [{r['x'][0]:+.3f},{r['x'][1]:+.3f}]  [{r['y'][0]:+.3f},{r['y'][1]:+.3f}]")

with open(R + 'neck_measure.json', 'w', encoding='utf-8') as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
sys.stdout.flush()
