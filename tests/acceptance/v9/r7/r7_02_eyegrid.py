"""R7-02: draw a world-space (mm) grid over the frozen-rig close-up.

Pure PIL.  The close-up camera is orthographic, so image row/col map linearly to world
z / y.  This renders the mapping back onto the image as labelled 10 mm rules, so the
painted eye and painted frame can be read off *and* the pixel-to-world mapping can be
checked against a known landmark (the nose bridge / the frame).

Usage:
  python -B r7_02_eyegrid.py --closeup <png> --probe <eyeprobe.json> --out <png>
"""
import argparse
import json

import numpy as np
from PIL import Image, ImageDraw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--closeup", required=True)
    ap.add_argument("--probe", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--zoom", type=float, default=2.0)
    ap.add_argument("--y0", type=float, default=None, help="crop y0 in mm rel. camera")
    ap.add_argument("--y1", type=float, default=None)
    ap.add_argument("--z0", type=float, default=None)
    ap.add_argument("--z1", type=float, default=None)
    a = ap.parse_args()

    with open(a.probe, encoding="utf-8") as f:
        prb = json.load(f)
    cam = prb["closeup_camera"]
    res = int(cam["resolution"])
    ortho = float(cam["ortho_scale"])
    cx0, cy0, cz0 = [float(v) for v in cam["center"]]
    mm_per_px = ortho * 1000.0 / res

    im = Image.open(a.closeup).convert("RGB")
    if im.size[0] != res:
        raise RuntimeError("unexpected closeup size %s" % (im.size,))
    draw = ImageDraw.Draw(im)

    def col_of(y_mm):
        return y_mm / mm_per_px + res / 2.0

    def row_of(z_mm):
        return res / 2.0 - z_mm / mm_per_px

    # grid every 5 mm, heavier every 10 mm; coordinates are mm relative to the camera
    # centre (so y=0 is the mid-point of the two eye centres, z=0 is the mid of head)
    for ymm in range(-60, 61, 5):
        c = col_of(ymm)
        if not (0 <= c < res):
            continue
        heavy = (ymm % 10 == 0)
        draw.line([(c, 0), (c, res)], fill=(0, 220, 120) if heavy else (0, 110, 60), width=1)
        if heavy:
            draw.text((c + 2, 4), "%d" % ymm, fill=(0, 255, 140))
    for zmm in range(-60, 61, 5):
        r = row_of(zmm)
        if not (0 <= r < res):
            continue
        heavy = (zmm % 10 == 0)
        draw.line([(0, r), (res, r)], fill=(255, 140, 0) if heavy else (140, 80, 0), width=1)
        if heavy:
            draw.text((4, r + 1), "%d" % zmm, fill=(255, 190, 60))

    # absolute world z of the chin and of the head top, for orientation
    for label, zabs in (("chin", 0.345), ("top", 0.494823)):
        r = row_of((zabs - cz0) * 1000.0)
        if 0 <= r < res:
            draw.line([(0, r), (res, r)], fill=(255, 0, 200), width=2)
            draw.text((6, r + 2), label, fill=(255, 0, 200))

    if a.y0 is not None:
        im = im.crop((int(col_of(a.y0)), int(row_of(a.z1)), int(col_of(a.y1)),
                      int(row_of(a.z0))))
    if a.zoom != 1.0:
        im = im.resize((int(im.size[0] * a.zoom), int(im.size[1] * a.zoom)),
                       Image.LANCZOS)
    im.save(a.out)
    print("EYEGRID_OK", a.out, im.size)


main()
