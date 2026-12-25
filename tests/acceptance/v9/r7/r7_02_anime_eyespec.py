"""R7-02-ANIME-FIX: fit the anime eye rule on the carve module's own iris finder.

The realistic rule set locates the painted iris as a connected *brown* face cluster of the
SKIN, inside a z band and constrained to a bilateral pair.  Its thresholds were fitted on
the realistic asset's palette (dark, low-saturation skin).  This asset is the opposite: a
pale warm face with a saturated orange fringe hanging over both eyes, so copying the
realistic numbers would either lock onto the fringe or find nothing.

This probe therefore calls the SAME functions the carve stage calls
(`r7_02_carve.find_iris_clusters` / `build_eye_spec`) with candidate threshold sets and
reports what each one finds.  The accepted set is the one whose two clusters land on the
anchors measured independently by the ray-cast route (r7_02_anime_eyevis.json:
L y=-22.92 z=402.06 mm, R y=+21.02 z=401.70 mm).

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_anime_eyespec.py -- \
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
import r7_02_carve as C
import r7_02_split as S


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
    anchors = {}
    for side, rc in (vis.get("eye_band", {}).get("per_side", {}) or {}).items():
        if rc.get("detected"):
            anchors[side] = (float(rc["center_y_mm"]), float(rc["center_z_mm"]))

    L.open_blend(A["blend"])
    ob = L.mesh_object()[0]
    cow, tris, uvs, mi = L.mesh_arrays(ob)
    hh = float(prt["landmarks"]["head_height"])
    chin = float(prt["landmarks"]["chin_z"])

    base = dict(S.DEFAULT_RULES["eye"])
    # ---- anime-specific starting point, derived from the measurements -------
    #  * iris anchor z ~= 402 mm, chin 348 mm, head height 138.7 mm => frac 0.389;
    #    the painted opening spans 389..415 mm => frac 0.296..0.483, so the band has to
    #    sit at 0.26..0.52 (the realistic 0.360..0.460 band is centred 10 mm too high).
    #  * the anime iris is a saturated amber/brown disc, NOT the realistic dark iris:
    #    measured val 0.45..0.80, sat 0.55..0.90, r-g 0.15..0.55, g-b 0.10..0.20.
    #  * the fringe has the same hue family (orange), so the discriminator cannot be
    #    colour alone -- the bilateral-pair + aspect + symmetry gates do that work, and
    #    the clusters are restricted to SKIN-labelled faces, which the partition assigns.
    # Candidate grid.  The anime eye interior is a DARK, highly saturated disc on a pale
    # warm face, and the fringe is BRIGHT saturated orange: the discriminator that
    # separates them is therefore "dark AND saturated", not the hue direction the
    # realistic rule uses.  brown_rg / brown_gb are relaxed to -1 so the hue gate is
    # effectively disabled and the value/saturation gate does the work.
    cands = []
    # NOTE on the hue gates: the code tests `r > g + brown_rg` and `g >= b - brown_gb`,
    # so "disable" means brown_rg very negative and brown_gb very positive (a large
    # POSITIVE brown_gb makes the second test unconditionally true).
    grid = [("D_realistic", {})]
    for vhi in (0.46, 0.62, 0.78):
        for sat in (0.40, 0.55):
            for zlo, zhi in ((0.28, 0.50), (0.24, 0.54)):
                grid.append((
                    "nov%.2f_s%.2f_z%.2f-%.2f" % (vhi, sat, zlo, zhi),
                    {"val_hi": vhi, "val_lo": 0.02, "sat_min": sat,
                     "brown_rg": -1.0, "brown_gb": 1.0,
                     "z_lo_frac": zlo, "z_hi_frac": zhi,
                     "normal_front_min": 0.35}))
    # the same, but keeping the "r >= g >= b" hue direction with the anime amplitudes
    for vhi in (0.62, 0.78):
        for rg, gb in ((0.02, 0.02), (0.06, 0.05)):
            grid.append((
                "hue_v%.2f_rg%.2f_gb%.2f" % (vhi, rg, gb),
                {"val_hi": vhi, "val_lo": 0.02, "sat_min": 0.40,
                 "brown_rg": rg, "brown_gb": gb,
                 "z_lo_frac": 0.24, "z_hi_frac": 0.54,
                 "normal_front_min": 0.35}))
    for tag, over in grid:
        rules = dict(S.DEFAULT_RULES)
        rules["eye"] = dict(base)
        rules["eye"].update(over)
        rules["chin_z"] = chin
        rules["head_height"] = hh
        rec = {"tag": tag, "overrides": over}
        try:
            picked, clusters, tex = C.find_iris_clusters(cow, tris, uvs, mi, lab,
                                                         rules, ob)
            rec["ok"] = True
            rec["clusters_top"] = [
                {"faces": c["faces"],
                 "center_mm": [round(float(c["center"][1]) * 1000, 2),
                               round(float(c["center"][2]) * 1000, 2)],
                 "extent_mm": [round(float(v) * 1000, 2) for v in c["extent"]],
                 "rgb": [round(float(v), 3) for v in np.median(rgb_f[c["faces"]], 0)]
                 if False else None}
                for c in clusters[:6]]
            rec["picked"] = [
                {"center_mm": [round(float(c["center"][1]) * 1000, 2),
                               round(float(c["center"][2]) * 1000, 2)],
                 "faces": c["faces"],
                 "extent_mm": [round(float(v) * 1000, 2) for v in c["extent"]]}
                for c in picked]
            rec["picked_sorted"] = [("L" if p["center_mm"][0] < 0 else "R",
                                     p["center_mm"]) for p in rec["picked"]]
            # distance to the independent anchors
            rec["anchor_err_mm"] = {}
            for c in picked:
                side = "L" if c["center"][1] < 0 else "R"
                if side in anchors:
                    rec["anchor_err_mm"][side] = [
                        round((float(c["center"][1]) * 1000) - anchors[side][0], 2),
                        round((float(c["center"][2]) * 1000) - anchors[side][1], 2)]
        except Exception as e:
            rec["ok"] = False
            rec["error"] = "%s: %s" % (type(e).__name__, e)
        cands.append(rec)

    rec_out = {"schema": "r7_02_anime_eyespec.v1", "blend": A["blend"],
               "blend_sha256": L.fsha(A["blend"]),
               "anchors_mm": {k: [round(v[0], 2), round(v[1], 2)]
                              for k, v in anchors.items()},
               "head_height_mm": round(hh * 1000, 2), "chin_z_mm": round(chin * 1000, 2),
               "base_eye_rule": base, "candidates": cands}
    if A.get("json"):
        with open(A["json"], "w", encoding="utf-8") as f:
            json.dump(rec_out, f, indent=1, default=float)
    L.log("EYESPEC_OK", json.dumps([
        {"tag": c["tag"], "ok": c["ok"], "picked": c.get("picked_sorted"),
         "err_mm": c.get("anchor_err_mm"), "error": c.get("error")} for c in cands],
        default=float))
    sys.stdout.flush()
    os._exit(0)


main()
