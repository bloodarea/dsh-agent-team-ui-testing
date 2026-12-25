"""R7-02: why does the cross-neck slab of F have empty levels?

r7_02_verify.py counts skin faces inside a 45 mm cylinder around the neck axis at 30
levels between cut_z-60 mm and chin+30 mm, and calls the neck "continuous" only when no
level is empty.  Three levels come back empty; this probe measures whether that is a
break in the skin or simply a height where the body is wider than the 45 mm cylinder.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_neckprobe.py -- \
      <split.blend> <out.json>
"""
import json
import os
import sys

import bpy
import numpy as np


def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    blend, outp = a[0], a[1]
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    ob = bpy.context.scene.objects.get("SKIN")
    me = ob.data
    nv = len(me.vertices)
    nl = len(me.loops)
    co = np.empty(nv * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    lv = np.empty(nl, dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    t = lv.reshape(-1, 3).astype(np.int64)
    M = np.array(ob.matrix_world, dtype=np.float64)
    cw = (co.reshape(-1, 3).astype(np.float64) @ M[:3, :3].T + M[:3, 3])
    cen = cw[t].mean(axis=1)
    # neck axis: same construction as r7_02_verify.cross_neck_slab
    axis = cen[(cen[:, 2] > 0.345)][:, :2].mean(axis=0)
    r = np.linalg.norm(cen[:, :2] - axis[None, :], axis=1)
    out = {"blend": blend, "neck_axis_xy": [round(float(x), 6) for x in axis],
           "levels": []}
    for zz in np.linspace(0.250, 0.375, 30):
        sel = np.abs(cen[:, 2] - zz) <= 0.002
        if not sel.any():
            out["levels"].append({"z": round(float(zz), 5), "faces": 0,
                                  "faces_within_45mm": 0, "min_radius_m": None})
            continue
        out["levels"].append({
            "z": round(float(zz), 5), "faces": int(sel.sum()),
            "faces_within_45mm": int((r[sel] <= 0.045).sum()),
            "min_radius_m": round(float(r[sel].min()), 5),
            "p05_radius_m": round(float(np.percentile(r[sel], 5)), 5),
        })
    os.makedirs(os.path.dirname(os.path.abspath(outp)), exist_ok=True)
    with open(outp, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    for L in out["levels"]:
        print("NECK|%s" % json.dumps(L), flush=True)
    sys.stdout.flush()
    os._exit(0)


main()
