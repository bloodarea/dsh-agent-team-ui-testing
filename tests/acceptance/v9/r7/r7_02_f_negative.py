"""R7-02 F negative control: prove the cross-neck criterion can fail.

Run:
  "D:\\Blender 5.3\\blender.exe" -b --factory-startup --python-exit-code 1 \
      --python tests/acceptance/v9/r7/r7_02_f_negative.py -- \
      --parts tests/acceptance/runs/v9-r7-02-real/parts/r7_02_parts.blend \
      --out tests/acceptance/evidence/v9/r7/r7-02/realistic --tag realistic

It re-uses the exact criterion implementation of r7_02_verify.py
(skin_f_metrics) on three face sets of the SAME vertex array:
  1. intact SKIN                     -> must PASS
  2. SKIN minus the whole neck band   -> must FAIL  (strong cut, 763 k faces)
  3. SKIN minus a 2 mm ring at chin   -> must FAIL  (weak cut, 24.7 k faces)
Exit code is 0 only when 1 passes and both cuts fail; the JSON + deletion masks
are written into --out so the counterexample is reproducible without this run.
"""
import json
import os
import sys
import time

import bpy
import numpy as np

sys.dont_write_bytecode = True   # importing r7_02_verify must not leave a .pyc

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import r7_02_lib as L          # noqa: E402
import r7_02_verify as V      # noqa: E402


def log(*a):
    print("[r7_02_f_negative]", *a, flush=True)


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
    tag = A.get("tag", "realistic")
    with open(os.path.join(out, "r7_02_partition.json"), encoding="utf-8") as f:
        prt = json.load(f)
    chin_z = float(prt["landmarks"]["chin_z"])
    T0 = time.time()
    L.open_blend(A["parts"])
    skin = bpy.context.scene.objects["SKIN"]
    me = skin.data
    nf = len(me.polygons)
    lv = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    t = lv.reshape(-1, 3).astype(np.int64)
    nv = len(me.vertices)
    co = np.empty(nv * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    mw = np.array(skin.matrix_world, dtype=np.float64)
    cow = co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
    log("mesh", nf, "faces", nv, "verts", "chin_z", chin_z)
    # same neck-axis rule as skin_f_metrics / cross_neck_slab (full precision, not
    # the 6-decimal value echoed in the JSON) so both artifacts cut identical faces
    fc_all = cow[t].mean(axis=1)
    axis_xy = fc_all[fc_all[:, 2] > chin_z][:, :2].mean(axis=0)

    def run(tris, want_path=True, axis_xy=None):
        return V.skin_f_metrics(tris, cow, nv, chin_z, axis_xy=axis_xy,
                                want_path=want_path)

    intact = run(t, axis_xy=axis_xy)
    fc = cow[t].mean(axis=1)
    r_face = np.linalg.norm(fc[:, :2] - axis_xy, axis=1)
    zmin = cow[:, 2][t].min(axis=1)
    zmax = cow[:, 2][t].max(axis=1)
    ring_strong = (np.abs(fc[:, 2] - chin_z) <= 0.06) & (r_face <= 0.06)
    ring_weak = ((zmin <= chin_z + 0.001) & (zmax >= chin_z - 0.001)
                 & (r_face <= 0.06))
    cut_strong = run(t[~ring_strong], axis_xy=axis_xy)
    cut_weak = run(t[~ring_weak], axis_xy=axis_xy)
    report = {
        "schema": "r7_02_f_negative.v1",
        "tag": tag,
        "parts_blend": A["parts"],
        "parts_sha256": L.fsha(A["parts"]),
        "chin_z": chin_z,
        "criterion": intact["criterion"],
        "intact": {"pass": intact["pass"],
                   "a_b_same_component": intact["a_b_same_component"],
                   "components": intact["components"],
                   "seed_a_faces": intact["seed_a_faces"],
                   "seed_b_faces": intact["seed_b_faces"],
                   "component_metrics": intact["component_metrics"],
                   "path": intact["path"]},
        "cut_strong": {"rule": ("delete every face whose centroid is in the neck "
                                "band |z-chin_z| <= 0.06 m and within 0.06 m of the "
                                "neck axis"),
                       "cut_faces": int(ring_strong.sum()),
                       "kept_faces": int((~ring_strong).sum()),
                       "pass": cut_strong["pass"],
                       "a_b_same_component": cut_strong["a_b_same_component"],
                       "components": cut_strong["components"],
                       "connecting_component_sizes":
                           cut_strong["connecting_component_sizes"],
                       "seed_a_faces": cut_strong["seed_a_faces"],
                       "seed_b_faces": cut_strong["seed_b_faces"]},
        "cut_weak": {"rule": ("delete one 2 mm thick ring in the neck band: every face "
                              "whose vertex z-range intersects chin_z +/- 0.001 m and "
                              "whose centroid is within 0.06 m of the neck axis"),
                     "cut_faces": int(ring_weak.sum()),
                     "kept_faces": int((~ring_weak).sum()),
                     "pass": cut_weak["pass"],
                     "a_b_same_component": cut_weak["a_b_same_component"],
                     "components": cut_weak["components"],
                     "connecting_component_sizes":
                         cut_weak["connecting_component_sizes"],
                     "seed_a_faces": cut_weak["seed_a_faces"],
                     "seed_b_faces": cut_weak["seed_b_faces"]},
        "expected": {"intact": "PASS", "cut_strong": "FAIL", "cut_weak": "FAIL"},
        "discriminates": bool(intact["pass"] and not cut_strong["pass"]
                              and not cut_weak["pass"]),
        "elapsed_s": round(time.time() - T0, 1),
    }
    # distinct from the file r7_02_verify.py writes for its own two cuts, so each
    # JSON keeps a mask hash that matches the file it names
    mask_path = os.path.join(out, "r7_02_f_negative_standalone_masks.npz")
    np.savez_compressed(mask_path, strong_cut=ring_strong.astype(np.uint8),
                        weak_cut=ring_weak.astype(np.uint8),
                        chin_z=np.float64(chin_z),
                        axis_xy=axis_xy)
    report["mask_file"] = mask_path
    report["mask_sha256"] = L.fsha(mask_path)
    with open(os.path.join(out, "r7_02_f_negative.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1, default=float)
    log("RESULT", json.dumps({
        "intact_pass": intact["pass"],
        "strong_cut_faces": int(ring_strong.sum()),
        "strong_cut_pass": cut_strong["pass"],
        "weak_cut_faces": int(ring_weak.sum()),
        "weak_cut_pass": cut_weak["pass"],
        "discriminates": report["discriminates"],
    }))
    log("wrote", os.path.join(out, "r7_02_f_negative.json"))
    sys.stdout.flush()
    os._exit(0 if report["discriminates"] else 1)


main()
