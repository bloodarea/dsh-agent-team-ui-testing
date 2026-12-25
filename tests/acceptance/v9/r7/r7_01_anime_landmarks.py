"""R7-01 anime: landmark extraction (chin / ear / neck axis / shoulder) for one asset.

Read-only numpy analysis over the dumped .npy arrays.

Landmark definitions (pre-registered)
-------------------------------------
front axis            : +x (both Tripo anime assets face +x; verified by orthographic renders)
mid-sagittal plane    : y = median y of face-region skin vertices
face front band       : for each 2 mm z slice, skin vertices with x >= x_max(slice) - 0.015
chin (jaw bottom)     : lowest z where the face front band is at least 55 mm wide in y
ear root              : lateralmost skin vertex in the 55 mm band above the chin
neck axis             : median (x, y) of skin vertices in a 40 mm band below the chin, inside r<0.09
shoulder line         : lateralmost skin vertex 12-40 mm below the chin
"""
import json
import sys

import numpy as np

R = 'tests/acceptance/runs/v9-r7-01-anime/probe/'
OUT = 'tests/acceptance/evidence/v9/r7/r7-01/anime/landmarks-src.json'


def analyse(n):
    co = np.load(R + n + '.co.npy').astype(np.float64)
    cls = np.load(R + n + '_color.cls.npy')
    z = co[:, 2]
    skin = cls == 1
    res = {"asset": n, "verts": int(len(co)),
           "bbox": [co.min(0).round(5).tolist(), co.max(0).round(5).tolist()],
           "hair_top_z": round(float(z.max()), 5)}

    # face zone guess: skin above 0.30 with large x
    m = skin & (z > 0.32) & (z < 0.42)
    ym = float(np.median(co[m, 1]))
    res["mid_sagittal_y"] = round(ym, 5)

    rows = []
    for z0 in np.arange(0.12, 0.48, 0.002):
        mm = skin & (z >= z0) & (z < z0 + 0.002)
        if mm.sum() < 5:
            continue
        c = co[mm]
        xmax = float(c[:, 0].max())
        band = c[c[:, 0] >= xmax - 0.015]
        if len(band) < 3:
            continue
        rows.append({"z": round(float(z0), 3), "n": int(mm.sum()),
                     "xmax": round(xmax, 4),
                     "band_y": [round(float(band[:, 1].min()), 4), round(float(band[:, 1].max()), 4)],
                     "band_w": round(float(band[:, 1].max() - band[:, 1].min()), 4),
                     "band_ymid": round(float((band[:, 1].max() + band[:, 1].min()) / 2), 4)})
    res["front_band_rows"] = rows

    # chin: lowest z where band width >= 0.055 (face) -> search from top down
    chin = None
    for r in rows:
        if r["band_w"] >= 0.055 and r["z"] > 0.15:
            chin = r["z"]  # keeps the last (lowest) match
    # the face is contiguous; take the lowest match that has >=3 consecutive rows above it wide
    wide = [r for r in rows if r["band_w"] >= 0.055]
    if wide:
        zs = sorted(r["z"] for r in wide)
        # last contiguous run
        end = zs[-1]
        run = [zs[-1]]
        for zz in reversed(zs[:-1]):
            if run[-1] - zz <= 0.006:
                run.append(zz)
            else:
                break
        chin = min(run)
    res["chin_z"] = round(float(chin), 4) if chin is not None else None

    if chin is not None:
        # ear root: lateralmost skin in [chin, chin+0.055]
        me = skin & (z >= chin) & (z <= chin + 0.055) & (co[:, 0] > 0.0)
        ce = co[me]
        il = int(np.argmax(ce[:, 1] - ym))
        ir = int(np.argmin(ce[:, 1] - ym))
        res["ear_left"] = ce[il].round(4).tolist()
        res["ear_right"] = ce[ir].round(4).tolist()
        res["head_half_width_y"] = round(float(abs(ce[il, 1] - ym) + abs(ce[ir, 1] - ym)) / 2, 4)

        # neck axis: skin in [chin-0.04, chin], r < 0.09 of face centre
        cx = float(np.median(co[skin & (z > chin + 0.02) & (z < chin + 0.10), 0]))
        mn = skin & (z < chin) & (z > chin - 0.045) & (np.hypot(co[:, 0] - cx, co[:, 1] - ym) < 0.09)
        if mn.sum() > 30:
            cn = co[mn]
            res["neck_axis"] = [round(float(np.median(cn[:, 0])), 4), round(float(np.median(cn[:, 1])), 4)]
            res["neck_section"] = {
                "z_band": [round(float(chin - 0.045), 4), round(float(chin), 4)],
                "n": int(mn.sum()),
                "x": [round(float(cn[:, 0].min()), 4), round(float(cn[:, 0].max()), 4)],
                "y": [round(float(cn[:, 1].min()), 4), round(float(cn[:, 1].max()), 4)],
                "radius_x": round(float((cn[:, 0].max() - cn[:, 0].min()) / 2), 4),
                "radius_y": round(float((cn[:, 1].max() - cn[:, 1].min()) / 2), 4),
            }
        # shoulder: lateralmost skin 12..40 mm below chin
        ms = skin & (z >= chin - 0.040) & (z <= chin - 0.012)
        if ms.sum() > 30:
            cs = co[ms]
            jl = int(np.argmax(cs[:, 1] - ym))
            jr = int(np.argmin(cs[:, 1] - ym))
            res["shoulder"] = {"left": cs[jl].round(4).tolist(), "right": cs[jr].round(4).tolist(),
                               "half_span_y": round(float(abs(cs[jl, 1] - ym) + abs(cs[jr, 1] - ym)) / 2, 4),
                               "z_band": [round(float(chin - 0.040), 4), round(float(chin - 0.012), 4)]}
    return res


out = {}
for n in ['head', 'body']:
    out[n] = analyse(n)
    r = out[n]
    print('=' * 18, n, 'hair_top', r['hair_top_z'], 'chin', r['chin_z'], 'mid_y', r['mid_sagittal_y'])
    print('  earL', r.get('ear_left'), 'earR', r.get('ear_right'), 'head_half_w_y', r.get('head_half_width_y'))
    print('  neck_axis', r.get('neck_axis'), 'neck_section', r.get('neck_section'))
    print('  shoulder', r.get('shoulder'))
    if r['chin_z'] is not None:
        hh = r['hair_top_z'] - r['chin_z']
        print('  head height (hair_top - chin) =', round(hh, 4))
        print('  asset total height =', round(r['bbox'][1][2] - r['bbox'][0][2], 4),
              ' ratio =', round(hh / (r['bbox'][1][2] - r['bbox'][0][2]), 5))
    print()

with open(OUT, 'w', encoding='utf-8') as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print('WROTE', OUT)
sys.stdout.flush()
