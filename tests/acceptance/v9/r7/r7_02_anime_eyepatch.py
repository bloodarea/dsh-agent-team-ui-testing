"""R7-02-ANIME-FIX: measure the painted eye patch (size + label) around the anchors.

The anchor comes from two routes that already agree (mesh colour clusters and ray-cast
visible pixels, see r7_02_anime_eyescan.json / r7_02_anime_eyevis.json).  This probe
answers the two questions the carve rule actually needs:

  1. how big is the painted eye on the mesh -- i.e. the connected set of SKIN faces around
     the anchor whose texture is NOT skin.  The fringe covers part of it, but occlusion
     does not remove paint, so the patch has to follow the paint, not the visible part.
  2. which label do the eyelid / lash faces carry?  If they are HAIR they will be cut out
     with the patch and the eye part loses its lid line; the realistic line solved that
     with a lid relabel.  This probe measures whether that is needed here.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_anime_eyepatch.py -- \
      --blend <merged.blend> --out <evidence dir> [--json <out.json>]
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bpy
import numpy as np

import r7_02_lib as L


def args():
    a = sys.argv[sys.argv.index("--") + 1:]
    d = {}
    i = 0
    while i < len(a):
        if a[i].startswith("--"):
            d[a[i][2:].replace("-", "_")] = a[i + 1]
            i += 2
        else:
            i += 1
    return d


def main():
    A = args()
    out = A["out"]
    with open(os.path.join(out, "r7_02_partition.json"), encoding="utf-8") as f:
        prt = json.load(f)
    lab = np.load(os.path.join(out, "r7_02_labels.npz"))["labels"]
    with open(os.path.join(out, "r7_02_anime_eyevis.json"), encoding="utf-8") as f:
        vis = json.load(f)
    L.open_blend(A["blend"])
    ob = L.mesh_object()[0]
    cow, tris, uvs, mi = L.mesh_arrays(ob)
    cen, nrm, area = L.face_frames(cow, tris)
    rgb, tex = L.face_rgb(ob, uvs, tris, mi)
    rgb = np.nan_to_num(rgb, nan=0.5)
    hue, sat, val = L.to_hsv(rgb)
    nf = len(tris)
    chin = float(prt["landmarks"]["chin_z"])
    head_h = float(prt["landmarks"]["head_height"])
    hhw = float(prt["landmarks"]["head_half_width"])
    rules = prt["rules"]

    # skin reference = the pale face, measured not assumed
    face_oval = ((nrm[:, 0] > 0.20)
                 & (np.abs(cen[:, 1]) <= rules["face_absy_frac"] * hhw)
                 & (cen[:, 2] >= chin - 0.005)
                 & (cen[:, 2] <= chin + rules["face_top_frac"] * head_h))
    frac = (cen[:, 2] - chin) / head_h
    skin_lo = face_oval & (lab == 0) & (frac <= 0.30)
    skin_ref = np.median(rgb[skin_lo], axis=0) if skin_lo.sum() > 500 else \
        np.array([0.84, 0.78, 0.76])
    d_skin = np.linalg.norm(rgb - skin_ref[None, :], axis=1)

    anchors = {}
    for side, rec in (vis.get("eye_band", {}).get("per_side", {}) or {}).items():
        if rec.get("detected"):
            anchors[side] = (float(rec["center_y_mm"]) / 1000.0,
                             float(rec["center_z_mm"]) / 1000.0)

    rec = {"schema": "r7_02_anime_eyepatch.v1", "blend": A["blend"],
           "blend_sha256": L.fsha(A["blend"]),
           "skin_ref_rgb": [round(float(v), 4) for v in skin_ref],
           "skin_ref_faces": int(skin_lo.sum()),
           "chin_z": chin, "head_height": head_h, "head_half_width": hhw,
           "anchors_mm": {k: [round(v[0] * 1000, 2), round(v[1] * 1000, 2)]
                          for k, v in anchors.items()},
           "per_side": {}}

    for side, (ay, az) in anchors.items():
        d2 = (cen[:, 1] - ay) ** 2 + (cen[:, 2] - az) ** 2
        near = d2 < (0.026 ** 2)
        onskin = lab == 0
        for tag, thr in (("paint_d020", 0.20), ("paint_d015", 0.15),
                         ("paint_d025", 0.25)):
            sel = near & onskin & (d_skin > thr)
            ys, zs = cen[sel, 1], cen[sel, 2]
            if len(ys) < 20:
                rec["per_side"].setdefault(side, {})[tag] = {"faces": int(len(ys))}
                continue
            rec["per_side"].setdefault(side, {})[tag] = {
                "faces": int(len(ys)),
                "y_range_mm": [round(float(ys.min()) * 1000, 2),
                               round(float(ys.max()) * 1000, 2)],
                "z_range_mm": [round(float(zs.min()) * 1000, 2),
                               round(float(zs.max()) * 1000, 2)],
                "width_mm": round(float(ys.max() - ys.min()) * 1000, 2),
                "height_mm": round(float(zs.max() - zs.min()) * 1000, 2),
                "width_frac_head": round(float((ys.max() - ys.min()) / head_h), 4),
                "height_frac_head": round(float((zs.max() - zs.min()) / head_h), 4),
                "area_frac": round(float(area[sel].sum() / area.sum()), 8),
            }
        # what labels live in the disc: is the lid line HAIR?
        disc = d2 < (0.020 ** 2)
        rec["per_side"].setdefault(side, {})["disc_20mm_label_faces"] = {
            str(k): int((disc & (lab == k)).sum()) for k in range(5)}
        # nearest non-skin face to the anchor, by label
        rec["per_side"][side]["nearest_5mm"] = {
            str(k): int((disc & (d2 < 0.005 ** 2) & (lab == k)).sum())
            for k in range(5)}

    if A.get("json"):
        with open(A["json"], "w", encoding="utf-8") as f:
            json.dump(rec, f, indent=1, default=float)
    L.log("EYEPATCH_OK", json.dumps({
        "anchors": rec["anchors_mm"],
        "paint_d020": {s: rec["per_side"][s].get("paint_d020") for s in rec["per_side"]},
        "labels_20mm": {s: rec["per_side"][s].get("disc_20mm_label_faces")
                        for s in rec["per_side"]}}, default=float))
    sys.stdout.flush()
    os._exit(0)


main()
