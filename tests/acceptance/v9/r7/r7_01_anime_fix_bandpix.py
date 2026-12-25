"""O-05 pixel mask: list the exact pixels where the texture render is dark red-brown but the
clay render of the same camera is light, inside an explicit ROI.

The dark-band hypothesis is a *texture* artefact: same pixels, same camera, different shading
mode. Intersecting the two renders isolates those pixels without any hand-drawn rectangle
beyond the coarse ROI box (which only excludes the hair outside the collar).

Usage:
  python -B r7_01_anime_fix_bandpix.py <tex.png> <gray.png> <out.json> \
      <x0> <y0> <x1> <y1> [darkValueMax] [grayValueMin]
"""
import json
import sys

import numpy as np
from PIL import Image

TEX, GRAY, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
x0, y0, x1, y1 = (int(v) for v in sys.argv[4:8])
DV = int(sys.argv[8]) if len(sys.argv) > 8 else 155
GV = int(sys.argv[9]) if len(sys.argv) > 9 else 150

t = np.asarray(Image.open(TEX).convert("RGB")).astype(np.int16)
g = np.asarray(Image.open(GRAY).convert("RGB")).astype(np.int16)
r, gg, b = t[:, :, 0], t[:, :, 1], t[:, :, 2]
v = t.max(axis=2)
gv = g.max(axis=2)
dark_red = (v < DV) & (r > gg + 15) & (r > b + 25)
mask = np.zeros(v.shape, dtype=bool)
mask[y0:y1, x0:x1] = True
band = dark_red & (gv > GV) & mask

ys, xs = np.nonzero(band)
pix = [[int(x), int(y)] for x, y in zip(xs, ys)]
cols = t[ys, xs]
gcols = g[ys, xs]
res = {
    "texPng": TEX, "grayPng": GRAY, "roi": [x0, y0, x1, y1],
    "thresholds": {"darkValueMax": DV, "grayValueMin": GV},
    "pixelCount": len(pix),
    "rows": [int(ys.min()), int(ys.max())] if len(pix) else None,
    "cols": [int(xs.min()), int(xs.max())] if len(pix) else None,
    "texMedianRGB": [int(v_) for v_ in np.median(cols, axis=0)] if len(pix) else None,
    "texMeanRGB": [round(float(v_), 2) for v_ in cols.mean(axis=0)] if len(pix) else None,
    "grayMedianV": int(np.median(gcols.max(axis=1))) if len(pix) else None,
    "pixels": pix,
}
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False)
print("BANDPIX", json.dumps({k: v_ for k, v_ in res.items() if k != "pixels"}, ensure_ascii=False))
sys.stdout.flush()
