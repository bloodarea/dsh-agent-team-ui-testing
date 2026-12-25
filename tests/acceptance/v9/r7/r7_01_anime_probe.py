"""R7-01 anime head+body merge: read-only input probe.

Usage:
  "D:\\Blender 5.3\\blender.exe" -b --factory-startup --python-exit-code 1 \
      --python tests/acceptance/v9/r7/r7_01_anime_probe.py -- <input.blend> <out.json>

Reads a tripo .blend, never saves it, and emits structural + z-slice profiles
(count, radial extents) used to pick cut heights / neck ring parameters.
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    blend = argv[0]
    out = Path(argv[1])
    nbins = int(argv[2]) if len(argv) > 2 else 80
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)

    rep = {"file": blend, "objects": [], "images": []}
    for img in bpy.data.images:
        rep["images"].append({"name": img.name, "size": list(img.size), "filepath": img.filepath})
    for ob in bpy.data.objects:
        e = {"name": ob.name, "type": ob.type}
        if ob.type == "MESH":
            me = ob.data
            co = np.empty(len(me.vertices) * 3, dtype=np.float32)
            me.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)
            e.update({
                "verts": len(me.vertices), "polys": len(me.polygons),
                "loops": len(me.loops),
                "uv_layers": [u.name for u in me.uv_layers],
                "materials": [m.name if m else None for m in me.materials],
                "bbox_min": [float(x) for x in co.min(axis=0)],
                "bbox_max": [float(x) for x in co.max(axis=0)],
                "world_matrix": [list(r) for r in ob.matrix_world],
                "vertex_groups": len(ob.vertex_groups),
                "modifiers": [m.type for m in ob.modifiers],
                "shape_keys": bool(ob.data.shape_keys),
                "has_custom_normals": bool(me.has_custom_normals),
            })
            z = co[:, 2]
            r = np.sqrt(co[:, 0] ** 2 + co[:, 1] ** 2)
            edges = np.linspace(float(z.min()), float(z.max()), nbins + 1)
            idx = np.clip(np.searchsorted(edges, z, side="right") - 1, 0, nbins - 1)
            prof = []
            for b in range(nbins):
                m = idx == b
                c = int(m.sum())
                if c == 0:
                    prof.append({"b": b, "z0": round(float(edges[b]), 4), "z1": round(float(edges[b + 1]), 4), "n": 0})
                else:
                    prof.append({
                        "b": b, "z0": round(float(edges[b]), 4), "z1": round(float(edges[b + 1]), 4),
                        "n": c,
                        "r_p10": round(float(np.percentile(r[m], 10)), 4), "r_p50": round(float(np.percentile(r[m], 50)), 4),
                        "r_p90": round(float(np.percentile(r[m], 90)), 4), "r_max": round(float(r[m].max()), 4),
                        "x_min": round(float(co[m, 0].min()), 4), "x_max": round(float(co[m, 0].max()), 4),
                        "y_min": round(float(co[m, 1].min()), 4), "y_max": round(float(co[m, 1].max()), 4),
                    })
            e["z_profile"] = prof
            # radial histogram near a few candidate heights (neck hunt): per z-slice percentile of |x| for central band
            e["density_by_z_dx"] = [
                [round(float(edges[b]), 4), round(float(np.percentile(np.abs(co[idx == b, 0]), 95)), 4) if int((idx == b).sum()) else None]
                for b in range(nbins)
            ]
        rep["objects"].append(e)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print("PROBE_OK", blend, "->", out)


main()
