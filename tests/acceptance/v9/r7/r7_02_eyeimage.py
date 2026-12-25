"""R7-02: locate the two painted irises in the close-up render and convert them to
world (y, z).  Measurement only; no Blender call.

Why this is the anchor
----------------------
The partition pass derived its "eye socket" from dark faces inside a band of the head.
On this asset that band sat ~35 mm above the painted eyes and locked onto the eyebrow /
upper-frame region, so the globe it built was inside the closed head shell and hiding
it changed no pixel (that is the R7-02 root cause).

This script instead finds the LENS OPENINGS as the two enclosed regions of the glasses
frame (geometrically unambiguous, and they cannot contain eyebrow or hair), and then
picks, inside each lens, the largest connected brown blob: the painted iris.  The
glasses frame and the lens openings are detected, not assumed, and both are drawn on an
overlay so the numbers can be checked instead of trusted.

Usage:
  python -B r7_02_eyeimage.py --closeup <png> --probe <eyeprobe.json> --out <json> \
      --overlay <png>
"""
import argparse
import hashlib
import json
import os

import numpy as np
from PIL import Image, ImageDraw


def dilate(m, it=1):
    for _ in range(it):
        g = m.copy()
        g[1:, :] |= m[:-1, :]
        g[:-1, :] |= m[1:, :]
        g[:, 1:] |= m[:, :-1]
        g[:, :-1] |= m[:, 1:]
        m = g
    return m


def erode(m, it=1):
    return ~dilate(~m, it)


def components(mask):
    h, w = mask.shape
    seen = np.zeros((h, w), dtype=bool)
    out = []
    for r0, c0 in np.argwhere(mask):
        if seen[r0, c0]:
            continue
        stack = [(int(r0), int(c0))]
        seen[r0, c0] = True
        pix = []
        while stack:
            r, c = stack.pop()
            pix.append((r, c))
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    rr, cc = r + dr, c + dc
                    if 0 <= rr < h and 0 <= cc < w and mask[rr, cc] and not seen[rr, cc]:
                        seen[rr, cc] = True
                        stack.append((rr, cc))
        a = np.array(pix)
        out.append({"n": len(pix), "rows": a[:, 0], "cols": a[:, 1],
                    "r": (int(a[:, 0].min()), int(a[:, 0].max())),
                    "c": (int(a[:, 1].min()), int(a[:, 1].max())),
                    "rc": (float(a[:, 0].mean()), float(a[:, 1].mean()))})
    out.sort(key=lambda d: -d["n"])
    return out


def flood_from_border(free):
    h, w = free.shape
    seen = np.zeros((h, w), dtype=bool)
    stack = []
    for c in range(w):
        for r in (0, h - 1):
            if free[r, c] and not seen[r, c]:
                seen[r, c] = True
                stack.append((r, c))
    for r in range(h):
        for c in (0, w - 1):
            if free[r, c] and not seen[r, c]:
                seen[r, c] = True
                stack.append((r, c))
    while stack:
        r, c = stack.pop()
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            rr, cc = r + dr, c + dc
            if 0 <= rr < h and 0 <= cc < w and free[rr, cc] and not seen[rr, cc]:
                seen[rr, cc] = True
                stack.append((rr, cc))
    return seen


def fsha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--closeup", required=True)
    ap.add_argument("--probe", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--overlay", default=None)
    a = ap.parse_args()

    with open(a.probe, encoding="utf-8") as f:
        prb = json.load(f)
    cam = prb["closeup_camera"]
    res = int(cam["resolution"])
    ortho = float(cam["ortho_scale"])
    cx0, cy0, cz0 = [float(v) for v in cam["center"]]
    mpp = ortho / res
    img = np.asarray(Image.open(a.closeup).convert("RGB"), dtype=np.float64) / 255.0
    if img.shape[0] != res or img.shape[1] != res:
        raise SystemExit("closeup must be %d square, got %s" % (res, img.shape))
    mx, mn = img.max(axis=2), img.min(axis=2)
    sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
    lum = img.mean(axis=2)
    R, G, B = img[..., 0], img[..., 1], img[..., 2]

    yy = (np.arange(res) - res / 2.0) * mpp + cy0
    zz = (res / 2.0 - np.arange(res)) * mpp + cz0
    Y = np.repeat(yy[None, :], res, axis=0)
    Z = np.repeat(zz[:, None], res, axis=1)

    # ---- 1. glasses frame -> two enclosed lens openings ---------------------
    frame = (lum < 0.22) & (sat < 0.45)
    frame = dilate(erode(dilate(frame, 3), 2), 3)
    comps = components(frame)
    if not comps:
        raise SystemExit("no dark frame found")
    fr = np.zeros_like(frame)
    for c in comps[:3]:
        fr[c["rows"], c["cols"]] = True
    fr = dilate(fr, 2)
    enclosed = (~fr) & ~flood_from_border(~fr)
    lenses = [c for c in components(enclosed) if c["n"] > 3000]
    if len(lenses) < 2:
        raise SystemExit("expected 2 lens openings, got %d" % len(lenses))
    lenses.sort(key=lambda c: c["c"][0])
    # y < 0 is the screen-left lens (see pixel_to_world below)
    named = {}
    for c in lenses[:2]:
        cyw = float(yy[int(round(c["rc"][1]))])
        named["L" if cyw < 0 else "R"] = c

    # ---- 2. iris = largest brown blob inside each lens ----------------------
    brown = ((R > G + 0.020) & (G >= B - 0.030) & (sat > 0.26)
             & (lum > 0.055) & (lum < 0.46) & (R - B > 0.035))
    out = {"schema": "r7_02_eyeimage.v3", "closeup": a.closeup,
           "closeup_sha256": fsha(a.closeup), "probe": a.probe,
           "probe_sha256": fsha(a.probe), "res": res, "m_per_px": mpp,
           "ortho_scale": ortho, "camera_center": [cx0, cy0, cz0],
           "pixel_to_world": {"y": "cy0 + (col - res/2)*mpp",
                              "z": "cz0 - (row - res/2)*mpp"},
           "lens_openings": {}, "eyes": {}}

    marks = Image.open(a.closeup).convert("RGB")
    dr = ImageDraw.Draw(marks)
    ov = np.asarray(marks, dtype=np.uint8).copy()

    for side, lc in named.items():
        lm = np.zeros_like(enclosed)
        lm[lc["rows"], lc["cols"]] = True
        out["lens_openings"][side] = {
            "px": lc["n"], "y_m": round(float(yy[int(round(lc["rc"][1]))]), 6),
            "z_m": round(float(zz[int(round(lc["rc"][0]))]), 6),
            "w_mm": round((lc["c"][1] - lc["c"][0] + 1) * mpp * 1000, 2),
            "h_mm": round((lc["r"][1] - lc["r"][0] + 1) * mpp * 1000, 2)}
        dr.rectangle([lc["c"][0], lc["r"][0], lc["c"][1], lc["r"][1]],
                     outline=(255, 200, 0), width=2)
        cands = [c for c in components(brown & lm) if c["n"] >= 250]
        rec = {"candidates": [{"n": c["n"],
                               "y_m": round(float(yy[int(round(c["rc"][1]))]), 6),
                               "z_m": round(float(zz[int(round(c["rc"][0]))]), 6),
                               "w_mm": round((c["c"][1] - c["c"][0] + 1) * mpp * 1000, 2),
                               "h_mm": round((c["r"][1] - c["r"][0] + 1) * mpp * 1000, 2)}
                              for c in cands[:4]]}
        # keep the most compact blob: an iris is roughly as wide as it is tall,
        # a lash line or a frame sliver is not
        good = []
        for c in cands:
            w = c["c"][1] - c["c"][0] + 1
            h = c["r"][1] - c["r"][0] + 1
            fill = c["n"] / float(w * h)
            ar = max(w, h) / float(max(min(w, h), 1))
            if ar <= 1.7 and fill >= 0.45 and w >= 8 and h >= 5:
                good.append((c, w, h, fill, ar))
        if not good:
            out["eyes"][side] = dict(rec, detected=False)
            continue
        c, w, h, fill, ar = max(good, key=lambda t: t[0]["n"])
        cyr, cxp = c["rc"]
        iy = float(yy[int(round(cxp))])
        iz = float(zz[int(round(cyr))])
        rec.update({
            "detected": True, "iris_px": c["n"],
            "iris_center_px": [round(float(cxp), 2), round(float(cyr), 2)],
            "iris_center_y_m": round(iy, 6),
            "iris_center_z_m": round(iz, 6),
            "iris_w_mm": round(w * mpp * 1000, 2),
            "iris_h_mm": round(h * mpp * 1000, 2),
            "iris_fill": round(float(fill), 3), "iris_aspect": round(float(ar), 3),
        })
        # pupil: darkest compact blob inside the iris
        rr, cc = np.ogrid[:res, :res]
        inside = ((rr - cyr) ** 2 + (cc - cxp) ** 2) <= (0.75 * max(w, h)) ** 2
        pcs = [q for q in components((lum < 0.085) & inside) if q["n"] >= 20]
        if pcs:
            q = pcs[0]
            rec["pupil_px"] = q["n"]
            rec["pupil_radius_mm"] = round(float(np.sqrt(q["n"] / np.pi)) * mpp * 1000, 2)
            rec["pupil_center_y_m"] = round(float(yy[int(round(q["rc"][1]))]), 6)
            rec["pupil_center_z_m"] = round(float(zz[int(round(q["rc"][0]))]), 6)
        out["eyes"][side] = rec
        ov[c["rows"], c["cols"]] = (0, 220, 0)
        dr.ellipse([cxp - 3, cyr - 3, cxp + 3, cyr + 3], fill=(255, 0, 255))
        dr.ellipse([cxp - w / 2.0, cyr - h / 2.0, cxp + w / 2.0, cyr + h / 2.0],
                   outline=(0, 255, 0), width=2)
        dr.text((cxp + 9, cyr - 9), side, fill=(255, 0, 255))

    # ---- 3. derived eye pair statistics ------------------------------------
    ex = out["eyes"]
    if all(k in ex and ex[k].get("detected") for k in ("L", "R")):
        yl, zl = ex["L"]["iris_center_y_m"], ex["L"]["iris_center_z_m"]
        yr, zr = ex["R"]["iris_center_y_m"], ex["R"]["iris_center_z_m"]
        out["pair"] = {
            "interocular_mm": round(abs(yr - yl) * 1000, 2),
            "dz_mm": round((zr - zl) * 1000, 2),
            "mid_y_m": round(0.5 * (yl + yr), 6),
            "mid_z_m": round(0.5 * (zl + zr), 6),
            "iris_diameter_mm": [ex["L"]["iris_w_mm"], ex["R"]["iris_w_mm"]],
        }
    if a.overlay:
        os.makedirs(os.path.dirname(os.path.abspath(a.overlay)), exist_ok=True)
        Image.fromarray(ov).save(a.overlay)
        marks.save(os.path.splitext(a.overlay)[0] + "_marks.png")
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, default=float)
    print("EYEIMAGE_OK", json.dumps({
        "lens": out["lens_openings"], "pair": out.get("pair"),
        "eyes": {k: {kk: v.get(kk) for kk in
                     ("detected", "iris_center_y_m", "iris_center_z_m", "iris_w_mm",
                      "iris_h_mm", "pupil_radius_mm")}
                 for k, v in out["eyes"].items()}}, indent=1))


main()
