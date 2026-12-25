"""R7-02-ANIME-FIX: measure the painted anime eye opening from visible geometry.

Combines two things that were measured independently:
  * `visibility.npz`  -- which pixel hit which face (ray cast, so hair that covers an eye
                         is excluded by depth, not by colour);
  * `closeup_front.png` -- the rendered colour of exactly those pixels.

From that it reports, per eye, the painted opening (sclera + iris + lash line) as a
world-space ellipse: centre, half-width and half-height in mm and as fractions of the
measured head height.  Those fractions are what the frozen anime eye rule is fitted on.

Usage (plain python):
  python -B r7_02_anime_eyeopen.py --vis <visibility.npz> --vis-json <eyevis.json> \
      --closeup <png> --out <json> --overlay <png>
"""
import argparse
import json
import os

import numpy as np
from PIL import Image, ImageDraw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vis", required=True)
    ap.add_argument("--vis-json", required=True)
    ap.add_argument("--closeup", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--overlay", required=True)
    ap.add_argument("--labels", required=True,
                    help="r7_02_labels.npz: the partition label of every face, so a "
                         "visible pixel can be attributed to its hit FACE, not colour")
    ap.add_argument("--anchors", default=None,
                    help="r7_02_anime_eyevis.json: the ray-cast iris anchor per side. "
                         "When given, the opening is measured as the connected non-pale "
                         "region AROUND that anchor instead of by a fixed band.")
    a = ap.parse_args()

    with open(a.vis_json, encoding="utf-8") as f:
        vj = json.load(f)
    z = np.load(a.vis)
    hits, rows, cols = z["hits"], z["rows"], z["cols"]
    lab = np.load(a.labels)["labels"]
    res = int(vj["res"])
    mpp = float(vj["ortho_scale"]) / res
    cy, cz = float(vj["camera_center"][1]), float(vj["camera_center"][2])
    img = np.asarray(Image.open(a.closeup).convert("RGB"), dtype=np.float64) / 255.0
    if img.shape[0] != res:
        im = Image.open(a.closeup).convert("RGB").resize((res, res), Image.LANCZOS)
        img = np.asarray(im, dtype=np.float64) / 255.0
    mx, mn = img.max(axis=2), img.min(axis=2)
    sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
    val = mx

    rec = {"schema": "r7_02_anime_eyeopen.v1", "res": res,
           "mpp_mm": round(mpp * 1000, 5),
           "source": {"vis": a.vis, "vis_json": a.vis_json, "closeup": a.closeup},
           "eyes": {}}

    # visible pixels only
    m = hits >= 0
    rr = np.repeat(rows[:, None], hits.shape[1], axis=1)[m]
    cc = np.repeat(cols[None, :], hits.shape[0], axis=0)[m]
    Y = (cc + 0.5 - res / 2.0) * mpp + cy
    Z = (res / 2.0 - (rr + 0.5)) * mpp + cz
    col = img[rr, cc]
    hit_lab = lab[hits[m]]
    v = val[rr, cc]
    s = sat[rr, cc]
    r_, g_, b_ = col[:, 0], col[:, 1], col[:, 2]

    # pale skin reference = the brightest low-saturation visible pixels on the face
    pale_sel = (v > 0.72) & (s < 0.16)
    pale = np.median(col[pale_sel], axis=0) if pale_sel.sum() > 500 else \
        np.array([0.84, 0.78, 0.76])
    d_pale = np.linalg.norm(col - pale[None, :], axis=1)
    rec["pale_ref_rgb"] = [round(float(x), 4) for x in pale]
    rec["pale_px"] = int(pale_sel.sum())

    # The eye interior = not pale, in the eye band, AND on a face the partition labelled
    # SKIN.  The label is what keeps the fringe out: the orange bangs are HAIR faces even
    # where they win the depth test, so they can never be mistaken for an eye.
    notpale = (d_pale > 0.14) & (v > 0.05)
    onskin = hit_lab == 0
    band = (np.abs(Y) > 0.005) & (np.abs(Y) < 0.055) & (Z > cz - 0.030) & \
           (Z < cz + 0.030)
    eye = notpale & band & onskin
    rec["skin_visible_px"] = int(onskin.sum())
    rec["notpale_on_skin_px"] = int((notpale & onskin).sum())
    rec["notpale_on_hair_px"] = int((notpale & ~onskin).sum())
    rec["notpale_px_in_band"] = int(eye.sum())

    # ---- anchor-driven opening ---------------------------------------------
    # A fixed band also catches the eyelid crease and the shadow under the fringe, which
    # inflated the first reading to 36 x 51 mm.  The opening is instead the connected
    # non-pale region that CONTAINS the measured iris, restricted to SKIN faces and to a
    # 30 mm disc around the anchor -- so it can only be as large as the eye itself.
    anchors = {}
    if a.anchors:
        with open(a.anchors, encoding="utf-8") as f:
            aj = json.load(f)
        for side, rec_ in (aj.get("eye_band", {}).get("per_side", {}) or {}).items():
            if rec_.get("detected"):
                anchors[side] = (float(rec_["center_y_mm"]) / 1000.0,
                                 float(rec_["center_z_mm"]) / 1000.0)
    rec["anchors_mm"] = {k: [round(v[0] * 1000, 2), round(v[1] * 1000, 2)]
                         for k, v in anchors.items()}
    rec["opening_by_anchor"] = {}
    if anchors:
        try:
            from scipy import ndimage
        except Exception:
            ndimage = None
        for side, (ay, az) in anchors.items():
            near = onskin & (np.hypot(Y - ay, Z - az) < 0.030)
            m2 = notpale & near
            if ndimage is not None and m2.sum() >= 50:
                # The visible pixels are a flat list, so connectivity has to be taken on
                # the IMAGE (row, col) grid: labelling the flat array would only measure
                # adjacency in storage order, which is not adjacency on screen.
                img2 = np.zeros((res, res), dtype=bool)
                img2[rr[m2], cc[m2]] = True
                labimg, _n = ndimage.label(img2)
                # index of the visible pixel nearest the anchor (argmin over the COMPACT
                # list, not over the full visible list)
                sel = np.where(m2)[0]
                seed = int(sel[int(np.argmin(np.hypot(Y[sel] - ay, Z[sel] - az)))])
                cid = labimg[rr[seed], cc[seed]]
                keep = np.zeros(m2.shape, dtype=bool)
                keep[m2] = labimg[rr[m2], cc[m2]] == cid
                m2 = keep
            ys, zs = Y[m2], Z[m2]
            if len(ys) < 50:
                rec["opening_by_anchor"][side] = {"detected": False,
                                                  "px": int(len(ys))}
                continue
            yw = float(np.quantile(ys, 0.99) - np.quantile(ys, 0.01)) / 2.0
            zh = float(np.quantile(zs, 0.99) - np.quantile(zs, 0.01)) / 2.0
            rec["opening_by_anchor"][side] = {
                "detected": True, "px": int(m2.sum()),
                "center_y_mm": round(float(np.median(ys)) * 1000, 2),
                "center_z_mm": round(float(np.median(zs)) * 1000, 2),
                "half_w_mm": round(yw * 1000, 2), "half_h_mm": round(zh * 1000, 2),
                "y_range_mm": [round(float(ys.min()) * 1000, 2),
                               round(float(ys.max()) * 1000, 2)],
                "z_range_mm": [round(float(zs.min()) * 1000, 2),
                               round(float(zs.max()) * 1000, 2)],
                "opening_mm": [round(yw * 2000, 2), round(zh * 2000, 2)],
            }

    vis_img = Image.open(a.closeup).convert("RGB")
    if vis_img.size != (res, res):
        vis_img = vis_img.resize((res, res), Image.LANCZOS)
    dr = ImageDraw.Draw(vis_img)

    for side, sgn in (("L", -1.0), ("R", 1.0)):
        m2 = eye & (np.sign(Y) == sgn)
        ys, zs = Y[m2], Z[m2]
        if len(ys) < 100:
            rec["eyes"][side] = {"detected": False, "px": int(len(ys))}
            continue
        # robust centre: median is not dragged by a few stray lash pixels
        ycen, zcen = float(np.median(ys)), float(np.median(zs))
        # ellipse half-axes from the interquartile spread (robust to the lash tail)
        yw = float(np.quantile(ys, 0.98) - np.quantile(ys, 0.02)) / 2.0
        zh = float(np.quantile(zs, 0.98) - np.quantile(zs, 0.02)) / 2.0
        rec["eyes"][side] = {
            "detected": True, "px": int(m2.sum()),
            "center_y_mm": round(ycen * 1000, 2),
            "center_z_mm": round(zcen * 1000, 2),
            "center": [round(ycen, 6), round(zcen, 6)],
            "half_w_mm": round(yw * 1000, 2), "half_h_mm": round(zh * 1000, 2),
            "y_range_mm": [round(float(ys.min()) * 1000, 2),
                           round(float(ys.max()) * 1000, 2)],
            "z_range_mm": [round(float(zs.min()) * 1000, 2),
                           round(float(zs.max()) * 1000, 2)],
            "opening_mm": [round(yw * 2000, 2), round(zh * 2000, 2)],
        }
        # draw the fitted ellipse so the numbers can be checked on the pixels
        cxp = ycen / mpp + res / 2.0
        cyp = res / 2.0 - zcen / mpp
        dr.ellipse([cxp - yw / mpp, cyp - zh / mpp, cxp + yw / mpp, cyp + zh / mpp],
                   outline=(255, 0, 255) if side == "L" else (0, 255, 255), width=2)

    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, default=float)
    os.makedirs(os.path.dirname(os.path.abspath(a.overlay)), exist_ok=True)
    vis_img.save(a.overlay)
    print("EYEOPEN_OK", a.out, json.dumps(rec["eyes"], default=float)[:700])


main()
