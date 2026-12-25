"""O-05 pixel localisation: find the dark red-brown band in the collar-top region.

Reads the paired renders (texture vs clay) of the SAME camera and reports, per image row,
how many pixels are "dark red-brown" (low value, red-dominant) and how many are "light"
(the white ruffle). The band is the row range where the texture render is dark but the clay
render is light at the same pixels -> proves the band is a texture/UV artefact, not geometry,
and gives the exact pixel rows to ray-cast in Blender.

Usage:  python -B r7_01_anime_fix_bandimg.py <tex.png> <gray.png> <out.json>
"""
import json
import sys

import numpy as np
from PIL import Image

TEX = sys.argv[1]
GRAY = sys.argv[2]
OUT = sys.argv[3]


def load(p):
    im = Image.open(p).convert("RGB")
    return np.asarray(im).astype(np.int16)


def main():
    t = load(TEX)
    g = load(GRAY)
    h, w, _ = t.shape
    r, gg, b = t[:, :, 0], t[:, :, 1], t[:, :, 2]
    v = t.max(axis=2)
    # dark red-brown: value well below the white ruffle, red-dominant
    dark_red = (v < 150) & (r > gg + 18) & (r > b + 30)
    gv = g.max(axis=2)
    light_gray = gv > 150
    band = dark_red & light_gray

    rows = []
    for y in range(h):
        n_dark = int(dark_red[y].sum())
        n_band = int(band[y].sum())
        if n_dark == 0 and n_band == 0:
            continue
        xs = np.nonzero(band[y])[0]
        rows.append({"row": y, "darkRed": n_dark, "band": n_band,
                     "bandX": [int(xs.min()), int(xs.max())] if len(xs) else None,
                     "texMedianRGB": [int(np.median(r[y][xs])), int(np.median(gg[y][xs])),
                                      int(np.median(b[y][xs]))] if len(xs) else None,
                     "grayMedianV": int(np.median(gv[y][xs])) if len(xs) else None})
    ys = np.nonzero(band.any(axis=1))[0]
    res = {"texPng": TEX, "grayPng": GRAY, "size": [w, h],
           "bandPixels": int(band.sum()), "darkRedPixels": int(dark_red.sum()),
           "bandRows": [int(ys.min()), int(ys.max())] if len(ys) else None,
           "bandCols": [int(np.nonzero(band.any(axis=0))[0].min()),
                        int(np.nonzero(band.any(axis=0))[0].max())] if len(ys) else None,
           "rows": rows}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("BAND", json.dumps({k: v for k, v in res.items() if k != "rows"}, ensure_ascii=False))
    for row in rows[:6] + rows[-6:] if len(rows) > 12 else rows:
        print(" row", json.dumps(row))
    sys.stdout.flush()


main()
