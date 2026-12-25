"""R7-02-ANIME-FIX: pixel route for the anime iris, restricted to projected SKIN faces.

Route P of r7_02_anime_eyescan.py classified close-up pixels by colour alone, and on this
asset the orange fringe hangs over both eyes, so a colour-only blob merges hair with iris.
This script removes that ambiguity geometrically: it projects the *SKIN-labelled* faces
through the same close-up camera, and only classifies pixels that land inside that
projection.  Hair cannot contribute, because hair faces are not in the projected set.

It then reports, per eye, the painted iris centre and the painted eye opening in world mm,
so they can be compared with the mesh route (route M) cluster centres.  Two independent
routes that agree are what the frozen eye rule is allowed to be fitted on.

Usage (plain python, no Blender; needs the eyescan json + closeup + a projected mask):
  python -B r7_02_anime_eyepix.py --scan <eyescan.json> --closeup <png> \
      --skinmask <npz> --out <json> --overlay <png>
"""
import argparse
import json
import os

import numpy as np
from PIL import Image, ImageDraw

try:
    from scipy import ndimage
except Exception:                                    # pragma: no cover
    ndimage = None


def label(mask):
    """4-connected components without scipy (row-run union find)."""
    h, w = mask.shape
    lab = np.zeros((h, w), dtype=np.int32)
    parent = [0]

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    nxt = 0
    for r in range(h):
        row = mask[r]
        if not row.any():
            continue
        cols = np.where(row)[0]
        # runs
        brk = np.where(np.diff(cols) > 1)[0]
        starts = np.concatenate(([0], brk + 1))
        ends = np.concatenate((brk, [len(cols) - 1]))
        prev = [] if r == 0 else [lab[r - 1, c] for c in cols]
        prev_cols = [] if r == 0 else list(cols)
        prev_map = dict(zip(prev_cols, prev)) if r else {}
        run_ids = []
        for s, e in zip(starts, ends):
            c0, c1 = int(cols[s]), int(cols[e])
            touch = set()
            for c in range(c0, c1 + 1):
                v = prev_map.get(c)
                if v:
                    touch.add(find(v))
            if not touch:
                nxt += 1
                parent.append(nxt)
                rid = nxt
            else:
                tl = sorted(touch)
                rid = tl[0]
                for t in tl[1:]:
                    rt = find(t)
                    if rt != rid:
                        parent[rt] = rid
            for c in range(c0, c1 + 1):
                lab[r, c] = rid
            run_ids.append(rid)
    # flatten
    remap = {}
    out = np.zeros((h, w), dtype=np.int32)
    for v in np.unique(lab):
        if v == 0:
            continue
        r = find(int(v))
        if r not in remap:
            remap[r] = len(remap) + 1
        out[lab == v] = remap[r]
    return out, len(remap)


def comps(mask, min_px=200):
    if ndimage is not None:
        lab, n = ndimage.label(mask)
        out = []
        for i in range(1, n + 1):
            m = lab == i
            if m.sum() < min_px:
                continue
            out.append(m)
        out.sort(key=lambda m: -int(m.sum()))
        return out
    lab, n = label(mask)
    out = []
    for i in range(1, n + 1):
        m = lab == i
        if m.sum() < min_px:
            continue
        out.append(m)
    out.sort(key=lambda m: -int(m.sum()))
    return out


def close(mask, it=2):
    if ndimage is not None:
        return ndimage.binary_closing(mask, iterations=it)
    return mask


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", required=True)
    ap.add_argument("--closeup", required=True)
    ap.add_argument("--skinmask", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--overlay", required=True)
    ap.add_argument("--min-px", type=int, default=250)
    a = ap.parse_args()

    with open(a.scan, encoding="utf-8") as f:
        sc = json.load(f)
    cam = sc["closeup_camera"]
    res = int(cam["resolution"])
    ortho = float(cam["ortho_scale"])
    cy, cz = float(cam["center"][1]), float(cam["center"][2])
    mpp = ortho / res
    skin = np.load(a.skinmask)["skin"].astype(bool)
    if skin.shape != (res, res):
        raise SystemExit("skin mask %s != %d square" % (skin.shape, res))
    img = np.asarray(Image.open(a.closeup).convert("RGB"), dtype=np.float64) / 255.0
    mx, mn = img.max(axis=2), img.min(axis=2)
    sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
    val = mx
    R, G, B = img[..., 0], img[..., 1], img[..., 2]

    ri = np.repeat(np.arange(res)[:, None], res, axis=1)
    ci = np.repeat(np.arange(res)[None, :], res, axis=0)
    Z = (res / 2.0 - ri) * mpp + cz
    Y = (ci - res / 2.0) * mpp + cy

    chin = float(sc["landmarks"]["chin_z"])
    head_h = float(sc["landmarks"]["head_height"])
    frac = (Z - chin) / head_h
    # the eye band, in the SAME fractional units the mesh rule uses, so the two routes
    # cannot be compared on different anatomy
    band = (frac >= 0.25) & (frac <= 0.75) & (np.abs(Y) > 0.006) & (np.abs(Y) < 0.050)
    zone = skin & band

    # iris / pupil: the eye interior is the only place on this face that is not pale skin.
    # "pale skin" is measured here, not assumed: median of the SKIN pixels in the band.
    band_px = skin & band
    pale_ref = np.median(img[band_px], axis=0) if band_px.sum() > 500 else \
        np.array([0.84, 0.78, 0.76])
    d_pale = np.linalg.norm(img - pale_ref[None, None, :], axis=2)
    iris = zone & (d_pale > 0.16) & (val > 0.15)
    iris = close(iris, 2)
    sclera = zone & (val > 0.74) & (sat < 0.16)
    eye = close(iris | sclera, 3)

    rec = {"schema": "r7_02_anime_eyepix.v1",
           "closeup": a.closeup, "scan": a.scan,
           "camera": cam, "mpp_mm": round(mpp * 1000, 4),
           "skin_px": int(skin.sum()), "band_px": int(band_px.sum()),
           "pale_ref_rgb": [round(float(v), 4) for v in pale_ref],
           "iris_rule": {"d_pale_min": 0.16, "val_min": 0.15},
           "band_frac": [0.25, 0.75], "band_absy_mm": [6, 50],
           "eyes": {}}

    def side_stats(masks, tag):
        out = []
        for m in masks:
            r2, c2 = np.where(m)
            yy, zz = Y[r2, c2], Z[r2, c2]
            out.append({
                "tag": tag, "px": int(m.sum()),
                "center_y_mm": round(float(yy.mean()) * 1000, 2),
                "center_z_mm": round(float(zz.mean()) * 1000, 2),
                "y_range_mm": [round(float(yy.min()) * 1000, 2),
                               round(float(yy.max()) * 1000, 2)],
                "z_range_mm": [round(float(zz.min()) * 1000, 2),
                               round(float(zz.max()) * 1000, 2)],
                "width_mm": round(float(yy.max() - yy.min()) * 1000, 2),
                "height_mm": round(float(zz.max() - zz.min()) * 1000, 2),
                "frac_z": round(float((zz.mean() - chin) / head_h), 4)})
        return out

    for side, sgn in (("L", -1.0), ("R", 1.0)):
        zside = zone & (np.sign(Y) == sgn)
        im = [m for m in comps(zside & (d_pale > 0.16) & (val > 0.15), a.min_px)]
        em = [m for m in comps(zside & ((d_pale > 0.16) & (val > 0.15) |
                                        ((val > 0.74) & (sat < 0.16))), a.min_px)]
        rec["eyes"][side] = {"iris_components": side_stats(im[:4], "iris"),
                             "eye_components": side_stats(em[:4], "eye")}

    # ---- overlay -----------------------------------------------------------
    os.makedirs(os.path.dirname(os.path.abspath(a.overlay)), exist_ok=True)
    vis = Image.open(a.closeup).convert("RGB")
    dr = ImageDraw.Draw(vis)
    # tint the projected SKIN mask so the geometric restriction is visible
    arr = np.asarray(vis).copy()
    tint = arr.copy()
    tint[skin] = (tint[skin] * 0.55 + np.array([0, 70, 0])).astype(np.uint8)
    vis = Image.fromarray(tint)
    dr = ImageDraw.Draw(vis)
    for side in ("L", "R"):
        for e in rec["eyes"][side]["iris_components"][:1]:
            col = (255, 0, 255) if side == "L" else (0, 255, 255)
            dr.ellipse([e["y_range_mm"][0] / 1000.0 / mpp + res / 2.0,
                        res / 2.0 - e["z_range_mm"][1] / 1000.0 / mpp,
                        e["y_range_mm"][1] / 1000.0 / mpp + res / 2.0,
                        res / 2.0 - e["z_range_mm"][0] / 1000.0 / mpp],
                       outline=col, width=3)
            dr.text((e["y_range_mm"][0] / 1000.0 / mpp + res / 2.0,
                     res / 2.0 - e["z_range_mm"][1] / 1000.0 / mpp - 14),
                    "%s iris y%.1f z%.1f" % (side, e["center_y_mm"], e["center_z_mm"]),
                    fill=col)
        for e in rec["eyes"][side]["eye_components"][:1]:
            col = (255, 255, 0) if side == "L" else (0, 200, 255)
            dr.ellipse([e["y_range_mm"][0] / 1000.0 / mpp + res / 2.0,
                        res / 2.0 - e["z_range_mm"][1] / 1000.0 / mpp,
                        e["y_range_mm"][1] / 1000.0 / mpp + res / 2.0,
                        res / 2.0 - e["z_range_mm"][0] / 1000.0 / mpp],
                       outline=col, width=2)
    vis.save(a.overlay)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, default=float)
    print("EYEPIX_OK", a.out, json.dumps({
        s: {"iris": rec["eyes"][s]["iris_components"][:1],
            "eye": rec["eyes"][s]["eye_components"][:1]} for s in ("L", "R")},
        default=float)[:900])


main()
