"""R7-01 anime: zone probe using saved component roots (all components, not only top-64).

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_zone_probe.py -- <blend> <roots.npy> <out.json> [zlo zhi]

Reports every connected component (>=64 verts) with bbox and whether it crosses a z window.
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    blend = argv[0]
    roots = np.load(argv[1]).astype(np.int64)
    out = Path(argv[2])
    zlo = float(argv[3]) if len(argv) > 3 else None
    zhi = float(argv[4]) if len(argv) > 4 else None

    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    ob = [o for o in bpy.data.objects if o.type == "MESH"][0]
    me = ob.data
    nv = len(me.vertices)
    co = np.empty(nv * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)

    uniq, inv, cnt = np.unique(roots, return_inverse=True, return_counts=True)
    rows = []
    for k in range(len(uniq)):
        if cnt[k] < 64:
            continue
        m = inv == k
        c = co[m]
        rows.append({
            "id": int(k), "verts": int(cnt[k]),
            "z": [round(float(c[:, 2].min()), 4), round(float(c[:, 2].max()), 4)],
            "x": [round(float(c[:, 0].min()), 4), round(float(c[:, 0].max()), 4)],
            "y": [round(float(c[:, 1].min()), 4), round(float(c[:, 1].max()), 4)],
            "cx": round(float(c[:, 0].mean()), 4), "cy": round(float(c[:, 1].mean()), 4),
        })
    rows.sort(key=lambda r: -r["verts"])
    summary = {
        "file": blend, "ncomp_all": int(len(uniq)), "ncomp_ge64": len(rows),
        "verts_in_ge64": int(sum(r["verts"] for r in rows)),
        "size_hist": {"lt64": int((cnt < 64).sum()), "64_500": int(((cnt >= 64) & (cnt < 500)).sum()),
                      "500_5000": int(((cnt >= 500) & (cnt < 5000)).sum()), "ge5000": int((cnt >= 5000).sum())},
        "components": rows,
    }
    if zlo is not None:
        cross = [r for r in rows if r["z"][0] <= zlo <= r["z"][1]]
        cross.sort(key=lambda r: -r["verts"])
        summary["cross_zlo"] = {"z": zlo, "count": len(cross), "verts": int(sum(r["verts"] for r in cross)),
                                "components": cross[:80]}
        inwin = [r for r in rows if r["z"][1] >= zlo]
        summary["above_zlo"] = {"count": len(inwin), "verts": int(sum(r["verts"] for r in inwin)),
                                "components": inwin[:120]}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print("ZONE_OK ->", out)
    sys.stdout.flush()


main()
