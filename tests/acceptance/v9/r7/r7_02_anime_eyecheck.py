"""R7-02-ANIME-FIX: verify the anime iris measurement by projection overlay.

Takes the mesh-space iris candidates (route M of r7_02_anime_eyescan.py), projects their
face centroids through the SAME close-up camera that produced closeup_front.png, and draws
them on that image together with a mm grid.  A cluster is only accepted if the drawn
marker lands on the painted iris -- the numbers are checked, not trusted.

Usage (plain python, no Blender):
  python -B r7_02_anime_eyecheck.py --scan <eyescan.json> --closeup <png> \
      --out <overlay.png> --json <out.json>
"""
import argparse
import json
import os

import numpy as np
from PIL import Image, ImageDraw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", required=True)
    ap.add_argument("--closeup", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--json", required=True)
    a = ap.parse_args()

    with open(a.scan, encoding="utf-8") as f:
        sc = json.load(f)
    cam = sc["closeup_camera"]
    res = int(cam["resolution"])
    ortho = float(cam["ortho_scale"])
    cx, cy, cz = [float(v) for v in cam["center"]]
    mpp = ortho / res
    img = Image.open(a.closeup).convert("RGB")
    dr = ImageDraw.Draw(img)

    def to_px(x, y, z):
        # camera looks along -x; u right = +y, v up = +z (front view of the shared rig)
        col = (y - cy) / mpp + res / 2.0
        row = res / 2.0 - (z - cz) / mpp
        return col, row

    # mm grid every 10 mm with labels, so any reading can be re-derived from the image
    rec = {"grid_mm": 10, "camera": cam, "mpp_mm": mpp * 1000.0, "marks": []}
    half = ortho / 2.0
    g = 0.010
    k = int(np.floor(half / g))
    for i in range(-k, k + 1):
        dy = i * g
        col = (dy) / mpp + res / 2.0
        dr.line([(col, 0), (col, res)], fill=(0, 90, 0), width=1)
        dr.text((col + 2, 4), "%+d" % round(dy * 1000), fill=(0, 220, 0))
        dz = i * g
        row = res / 2.0 - (dz) / mpp
        dr.line([(0, row), (res, row)], fill=(0, 90, 0), width=1)
        dr.text((4, row + 1), "%+d" % round(dz * 1000), fill=(0, 220, 0))

    cols = [(255, 0, 255), (0, 255, 255), (255, 255, 0), (255, 128, 0),
            (0, 200, 255), (255, 60, 60)]
    for ci, c in enumerate(sc["route_m"]["clusters"][:8]):
        ctr = c["center"]
        col, row = to_px(ctr[0], ctr[1], ctr[2])
        col2, row2 = to_px(ctr[0], ctr[1] + c["extent"][1] / 2.0,
                           ctr[2] + c["extent"][2] / 2.0)
        rad = max(abs(col2 - col), abs(row2 - row), 3)
        dr.ellipse([col - rad, row - rad, col + rad, row + rad],
                   outline=cols[ci % len(cols)], width=3)
        dr.text((col + rad + 2, row - 6), "#%d %dpx" % (ci, c["faces"]),
                fill=cols[ci % len(cols)])
        rec["marks"].append({
            "rank": ci, "faces": c["faces"],
            "center_mm": [round(float(v) * 1000, 2) for v in ctr],
            "extent_mm": [round(float(v) * 1000, 2) for v in c["extent"]],
            "pixel": [round(float(col), 1), round(float(row), 1)],
            "radius_px": round(float(rad), 1)})
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    img.save(a.out)
    with open(a.json, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
    print("EYECHECK_OK", a.out, len(rec["marks"]))


main()
