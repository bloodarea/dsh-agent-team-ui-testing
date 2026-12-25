"""R7-02: dump the brown face clusters that the iris rule finds, so the rule can be
fixed against data instead of guesses.  Diagnostic only; writes nothing but stdout.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_eyemesh.py -- \
      <merged.blend> <labels.npz>
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import numpy as np

import r7_02_lib as L
import r7_02_carve as C


def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    blend, labels = a[0], a[1]
    L.open_blend(blend)
    ob = L.mesh_object()[0]
    cow, tris, uvs, mi = L.mesh_arrays(ob)
    lab = np.load(labels)["labels"]
    rgb, tex = L.face_rgb(ob, uvs, tris, mi)
    rgb = np.nan_to_num(rgb, nan=0.5)
    _h, sat, val = L.to_hsv(rgb)
    cen, nrm, area = L.face_frames(cow, tris)
    chin, head_h = 0.345, 0.149823
    r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    L.log("TEX", tex)
    for tag, rg, gb, smin, vlo, vhi in (
            ("A", 0.030, 0.020, 0.34, 0.055, 0.42),
            ("B", 0.045, 0.030, 0.42, 0.050, 0.40),
            ("C", 0.060, 0.040, 0.50, 0.045, 0.38)):
        cand = ((lab == 0) & (nrm[:, 0] > 0.35)
                & (cen[:, 2] > chin + 0.30 * head_h)
                & (cen[:, 2] < chin + 0.58 * head_h)
                & (r > g + rg) & (g >= b - gb) & (sat > smin)
                & (val > vlo) & (val < vhi))
        fids = np.where(cand)[0]
        vmap = {}
        for k, fid in enumerate(fids):
            for v in tris[fid]:
                vmap.setdefault(int(v), []).append(k)
        groups = C._uf_clusters(len(fids), vmap)
        rows = []
        for gi in groups:
            gg = np.asarray(gi)
            ar = area[fids[gg]].astype(np.float64)
            c = np.average(cen[fids[gg]], axis=0, weights=ar)
            lo = cen[fids[gg]].min(axis=0)
            hi = cen[fids[gg]].max(axis=0)
            rows.append((float(ar.sum()), len(gg), c, hi - lo))
        rows.sort(key=lambda t: -t[0])
        L.log("RULE", tag, "faces", len(fids), "clusters", len(rows))
        for s, n, c, ext in rows[:8]:
            L.log("  cl", n, "area %.2e" % s,
                  "c", [round(float(v), 4) for v in c],
                  "ext", [round(float(v) * 1000, 2) for v in ext])
    sys.stdout.flush()
    os._exit(0)


main()
