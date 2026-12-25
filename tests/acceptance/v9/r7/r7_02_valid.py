"""R7-02: numeric validity of every mesh in the split working copy.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_valid.py -- \
      <split.blend> <out.json>

No rendering: pure data checks (non-finite coordinates, index range, loop totals,
degenerate/duplicate faces, material slot range, zero-area faces).
"""
import hashlib
import json
import os
import sys

import bpy
import numpy as np


def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    blend, outp = a[0], a[1]
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    with open(blend, 'rb') as f:
        rec = {"blend": blend, "sha256": hashlib.file_digest(f, 'sha256').hexdigest(), "objects": {}}
    for ob in bpy.context.scene.objects:
        if ob.type != "MESH":
            continue
        me = ob.data
        nv, nl, nf = len(me.vertices), len(me.loops), len(me.polygons)
        co = np.empty(nv * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        lv = np.empty(nl, dtype=np.int32)
        me.loops.foreach_get("vertex_index", lv)
        lt = np.empty(nf, dtype=np.int32)
        me.polygons.foreach_get("loop_total", lt)
        mi = np.empty(nf, dtype=np.int32)
        me.polygons.foreach_get("material_index", mi)
        t = lv.reshape(-1, 3).astype(np.int64)
        # degenerate: repeated vertex inside a face
        degen = int(((t[:, 0] == t[:, 1]) | (t[:, 1] == t[:, 2])
                     | (t[:, 0] == t[:, 2])).sum())
        key = np.sort(t, axis=1)
        # exact duplicate faces (same unordered vertex triple).  (a*nv+b)*nv+c
        # overflows int64 at nv=4.3M (8e19 > 9.2e18), so rank the pair first:
        # rank*(nv+1)+c stays <= 8.4M*4.3M = 3.6e13.
        pair = key[:, 0].astype(np.int64) * np.int64(nv) + key[:, 1]
        _, pair_idx = np.unique(pair, return_inverse=True)
        h = pair_idx.astype(np.int64) * np.int64(nv + 1) + key[:, 2]
        uh, ch = np.unique(h, return_counts=True)
        del uh, key, pair, pair_idx, h
        p = co[t]
        cr = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        area2 = np.linalg.norm(cr, axis=1)
        rec["objects"][ob.name] = {
            "verts": int(nv), "loops": int(nl), "faces": int(nf),
            "loop_total_ok": bool(np.all(lt == 3)) and (nl == 3 * nf),
            "nonfinite_co": int((~np.isfinite(co)).sum()),
            "index_min": int(t.min()), "index_max": int(t.max()),
            "index_in_range": bool(t.min() >= 0 and t.max() < nv),
            "degenerate_faces": degen,
            "duplicate_faces": int((ch > 1).sum()),
            "zero_area_faces": int((area2 < 1e-18).sum()),
            "material_slots": len(me.materials),
            "material_index_max": int(mi.max()) if nf else -1,
            "material_index_ok": bool(nf == 0 or mi.max() < len(me.materials)),
            "uv_layers": len(me.uv_layers),
            "custom_normals": bool(me.has_custom_normals),
            "bbox_local": {"min": [round(float(x), 5) for x in co.min(axis=0)],
                           "max": [round(float(x), 5) for x in co.max(axis=0)]},
            "location": [round(float(x), 5) for x in ob.location],
        }
        print("VALID|%s|%s" % (ob.name, json.dumps(rec["objects"][ob.name])), flush=True)
    os.makedirs(os.path.dirname(os.path.abspath(outp)), exist_ok=True)
    with open(outp, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
    print("VALID_DONE", flush=True)
    sys.stdout.flush()
    os._exit(0)


main()
