"""R7-02-ANIME-FIX scratch probe: fit the anime iris rule on measured face colours.

Writes nothing into the evidence tree; it prints candidate cluster geometry for a small
grid of thresholds so the rule that goes into the frozen rules file is fitted on this
asset's own palette (the anime skin is pale/warm, the realistic one is dark; copying the
realistic thresholds would lock onto the orange fringe).

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_anime_eyefit.py -- \
      --blend <merged.blend> --out <evidence dir> --json <scratch.json>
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


def uf(n, vmap):
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for lst in vmap.values():
        a = lst[0]
        for b in lst[1:]:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra
    g = {}
    for i in range(n):
        g.setdefault(find(i), []).append(i)
    return list(g.values())


def main():
    A = args()
    with open(os.path.join(A["out"], "r7_02_partition.json"), encoding="utf-8") as f:
        prt = json.load(f)
    lab = np.load(os.path.join(A["out"], "r7_02_labels.npz"))["labels"]
    L.open_blend(A["blend"])
    ob = L.mesh_object()[0]
    cow, tris, uvs, mi = L.mesh_arrays(ob)
    cen, nrm, area = L.face_frames(cow, tris)
    rgb, tex = L.face_rgb(ob, uvs, tris, mi)
    rgb = np.nan_to_num(rgb, nan=0.5)
    hue, sat, val = L.to_hsv(rgb)
    rules = prt["rules"]
    chin = float(prt["landmarks"]["chin_z"])
    head_h = float(prt["landmarks"]["head_height"])
    hhw = float(prt["landmarks"]["head_half_width"])
    z = cen[:, 2]
    z_min, z_max = prt["landmarks"]["z_min"], prt["landmarks"]["z_max"]
    height = z_max - z_min
    cut = float(prt["landmarks"]["cut_z"])
    hair_curtain_top = cut - rules["hair_curtain_drop"] * height

    # reproduce the partition's own face_oval (this is the constraint that excludes hair)
    face_oval = ((nrm[:, 0] > 0.20)
                 & (np.abs(cen[:, 1]) <= rules["face_absy_frac"] * hhw)
                 & (z >= chin - 0.005) & (z <= chin + rules["face_top_frac"] * head_h))
    frac = (z - chin) / head_h
    rec = {"schema": "r7_02_anime_eyefit.v1", "blend": A["blend"],
           "blend_sha256": L.fsha(A["blend"]),
           "face_oval_faces": int(face_oval.sum()),
           "landmarks": prt["landmarks"], "rules_subset": {
               k: rules[k] for k in ("face_absy_frac", "face_top_frac",
                                     "hair_curtain_drop")}}

    # ---- skin reference from the LOWER face only (cheeks / mouth / chin) ----
    skin_lo = face_oval & (lab == 0) & (frac <= 0.30)
    rec["skin_lo_faces"] = int(skin_lo.sum())
    if skin_lo.sum() > 500:
        skin_ref = np.median(rgb[skin_lo], axis=0)
    else:
        skin_ref = np.array([0.84, 0.78, 0.76])
    rec["skin_lo_rgb"] = [round(float(x), 4) for x in skin_ref]
    d_skin = np.linalg.norm(rgb - skin_ref[None, :], axis=1)
    rec["face_oval_bands"] = []
    for lo, hi in [(0.0, 0.10), (0.10, 0.20), (0.20, 0.30), (0.30, 0.40),
                   (0.40, 0.50), (0.50, 0.60), (0.60, 0.70), (0.70, 0.80)]:
        s = face_oval & (frac >= lo) & (frac < hi)
        if s.sum() < 30:
            rec["face_oval_bands"].append({"frac": [lo, hi], "faces": int(s.sum())})
            continue
        rec["face_oval_bands"].append({
            "frac": [lo, hi], "faces": int(s.sum()),
            "rgb_med": [round(float(x), 3) for x in np.median(rgb[s], axis=0)],
            "sat_med": round(float(np.median(sat[s])), 4),
            "val_med": round(float(np.median(val[s])), 4),
            "d_skin_med": round(float(np.median(d_skin[s])), 4),
            "d_skin_p90": round(float(np.quantile(d_skin[s], 0.90)), 4),
            "dark_frac": round(float((val[s] < 0.55).mean()), 4),
        })

    # ---- threshold grid -----------------------------------------------------
    grid = []
    for dmin in (0.15, 0.20, 0.25, 0.30, 0.35):
        for vmax in (0.45, 0.55, 0.65, 0.75):
            for smin in (0.15, 0.25, 0.35):
                cand = (face_oval & (frac >= 0.25) & (frac <= 0.75)
                        & (d_skin > dmin) & (val < vmax) & (sat > smin)
                        & (np.abs(cen[:, 1]) > 0.004)
                        & (np.abs(cen[:, 1]) < 0.075))
                fids = np.where(cand)[0]
                row = {"d_skin_min": dmin, "val_max": vmax, "sat_min": smin,
                       "faces": int(len(fids))}
                if 50 <= len(fids) <= 400000:
                    vmap = {}
                    for k, fid in enumerate(fids):
                        for v in tris[fid]:
                            vmap.setdefault(int(v), []).append(k)
                    cl = []
                    for gi in uf(len(fids), vmap):
                        gg = np.asarray(gi)
                        a = area[fids[gg]].astype(np.float64)
                        if a.sum() <= 0:
                            continue
                        c = np.average(cen[fids[gg]], axis=0, weights=a)
                        cl.append({"faces": int(len(gg)),
                                   "center": [round(float(v), 5) for v in c],
                                   "r_mm": round(float(np.sqrt(a.sum() / np.pi) * 1000), 2)})
                    cl.sort(key=lambda d: -d["faces"])
                    row["clusters"] = cl[:6]
                    row["n_clusters"] = len(cl)
                    row["big2"] = cl[:2]
                grid.append(row)
    rec["grid"] = grid
    with open(A["json"], "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, default=float)
    L.log("EYEFIT_OK", A["json"])
    sys.stdout.flush()
    os._exit(0)


main()
