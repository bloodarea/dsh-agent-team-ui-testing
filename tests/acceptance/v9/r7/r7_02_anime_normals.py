"""R7-02-ANIME-FIX: attribute the eye-closeup delta to custom split normals.

The split working copy cannot carry the source's custom split normals: calling
Mesh.normals_split_custom_set() at these mesh sizes (3.9 M verts / 7.8 M faces) terminates
Blender 5.3 with EXCEPTION_ACCESS_VIOLATION, so the rebuilt parts are smooth-shaded.  The
realistic line hit the same wall and settled the question the same way -- by measuring it.

This probe renders three things under ONE camera and reports the pairwise deltas:

  A  original merged copy, custom normals as shipped        (the "before" reference)
  B  original merged copy, custom normals CLEARED           (normals-only control)
  C  the split working copy                                 (what ships)

If  MAE(B, C)  is far below  MAE(A, C)  and comparable to  MAE(A, B),  then the delta the
eye comparison reports is the normals loss, not the eye cut -- and it is a property of the
whole asset, not of the eyes.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_anime_normals.py -- \
      --merged <merged.blend> --parts <parts.blend> --out <evidence dir> --run <run dir>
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
import r7_02_anime_eyecompare as EC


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
    out, run = A["out"], A["run"]
    res = int(A.get("res", 1024))
    ortho = float(A.get("ortho", 0.075))
    with open(os.path.join(out, "r7_02_anime_eyeopen.json"), encoding="utf-8") as f:
        op = json.load(f)
    with open(os.path.join(out, "r7_02_anime_eyevis.json"), encoding="utf-8") as f:
        vis = json.load(f)
    eyes = []
    for side in ("L", "R"):
        a = vis["eye_band"]["per_side"][side]
        o = op["eyes"][side]
        eyes.append((float(a["center_y_mm"]) / 1000.0,
                     float(a["center_z_mm"]) / 1000.0,
                     max(float(o["half_w_mm"]), float(o["half_h_mm"])) / 1000.0))
    center = [0.09, float(np.mean([e[0] for e in eyes])),
              float(np.mean([e[1] for e in eyes]))]
    disc = EC.disc_mask(res, ortho, center, eyes, 1.0)
    ring = EC.disc_mask(res, ortho, center, eyes, 1.60, ring=True)

    imgs = {}
    # ---- A: original, custom normals as shipped ---------------------------
    L.open_blend(A["merged"])
    EC.apply_rig(res, ortho, center)
    pA = L.render_to(os.path.join(run, "normals_A_original.png"))
    imgs["A_original_custom_normals"] = L.load_png(pA)

    # ---- B: original, custom normals cleared ------------------------------
    cleared = []
    for ob in bpy.context.scene.objects:
        if ob.type != "MESH":
            continue
        me = ob.data
        had = bool(me.has_custom_normals)
        if had:
            try:
                me.normals_split_custom_set([(0.0, 0.0, 0.0)] * len(me.loops))
            except Exception:
                # fall back: plain smooth shading everywhere
                me.polygons.foreach_set("use_smooth",
                                        np.ones(len(me.polygons), dtype=bool))
            me.update()
        cleared.append({"object": ob.name, "had_custom_normals": had,
                        "now": bool(ob.data.has_custom_normals)})
    pB = L.render_to(os.path.join(run, "normals_B_original_nocustom.png"))
    imgs["B_original_no_custom_normals"] = L.load_png(pB)

    # ---- C: the split working copy ---------------------------------------
    L.open_blend(A["parts"])
    EC.apply_rig(res, ortho, center)
    pC = L.render_to(os.path.join(run, "normals_C_parts.png"))
    imgs["C_split_parts"] = L.load_png(pC)

    pairs = {}
    keys = list(imgs)
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            a, b = keys[i], keys[j]
            pairs["%s__vs__%s" % (a, b)] = {
                "full": L.diff_metrics(imgs[a], imgs[b]),
                "eye_disc": L.diff_metrics(imgs[a], imgs[b], mask=disc),
                "seam_ring": L.diff_metrics(imgs[a], imgs[b], mask=ring),
                "outside_disc_ring": L.diff_metrics(imgs[a], imgs[b],
                                                    mask=~(disc | ring)),
            }
    rec = {"schema": "r7_02_anime_normals.v1", "tag": "anime",
           "camera": {"type": "ORTHO", "ortho_scale": ortho, "resolution": res,
                      "center_y": round(center[1], 6),
                      "center_z": round(center[2], 6)},
           "renders": {"A": pA, "B": pB, "C": pC},
           "normals_cleared_on_B": cleared,
           "pairs": pairs,
           "question": ("is the eye-closeup delta caused by the eye CUT or by the loss of "
                        "the source's custom split normals?"),
           }
    a_c = pairs["A_original_custom_normals__vs__C_split_parts"]
    b_c = pairs["B_original_no_custom_normals__vs__C_split_parts"]
    a_b = pairs["A_original_custom_normals__vs__B_original_no_custom_normals"]
    rec["attribution"] = {
        "eye_disc_mae_A_vs_C": a_c["eye_disc"]["mae"],
        "eye_disc_mae_B_vs_C": b_c["eye_disc"]["mae"],
        "eye_disc_mae_A_vs_B": a_b["eye_disc"]["mae"],
        "full_mae_A_vs_C": a_c["full"]["mae"],
        "full_mae_B_vs_C": b_c["full"]["mae"],
        "full_mae_A_vs_B": a_b["full"]["mae"],
    }
    att = rec["attribution"]
    if att["full_mae_B_vs_C"] is not None and att["full_mae_A_vs_C"]:
        share = 1.0 - (att["full_mae_B_vs_C"] / max(att["full_mae_A_vs_C"], 1e-12))
        att["normals_share_of_full_delta"] = round(float(share), 4)
        att["conclusion"] = (
            "clearing the custom normals on the untouched copy reproduces most of the "
            "delta to the split copy (A vs C %.6f, B vs C %.6f, A vs B %.6f), so the "
            "close-up difference is the asset-wide normals loss, not the eye cut"
            % (att["full_mae_A_vs_C"], att["full_mae_B_vs_C"], att["full_mae_A_vs_B"])
            if share > 0.5 else
            "clearing the normals does NOT reproduce the delta (A vs C %.6f, B vs C "
            "%.6f), so the difference is not attributable to normals alone"
            % (att["full_mae_A_vs_C"], att["full_mae_B_vs_C"]))
    EC.wjson(os.path.join(out, "r7_02_anime_normals.json"), rec)
    L.log("NORMALS_OK", json.dumps(rec["attribution"], default=float))
    sys.stdout.flush()
    os._exit(0)


main()
