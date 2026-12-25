"""R7-01 realistic: export raw mesh arrays (npy) from a tripo .blend for offline analysis.

Usage: blender -b --factory-startup --python-exit-code 1 --python \
          r7_01_realistic_export.py -- <blend> <out_dir> <prefix>
Writes <prefix>_co.npy (float32 N,3), <prefix>_tris.npy (int32 F,3),
<prefix>_uv.npy (float32 L,2), <prefix>_meta.json.  Read-only on the blend.
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np


def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    blend, out_dir, prefix = a[0], Path(a[1]), a[2]
    out_dir.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    ob = [o for o in bpy.data.objects if o.type == "MESH"][0]
    me = ob.data
    co = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    lv = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    tris = lv.reshape(-1, 3)
    uv = np.empty(len(me.loops) * 2, dtype=np.float32)
    me.uv_layers[0].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    np.save(out_dir / f"{prefix}_co.npy", co)
    np.save(out_dir / f"{prefix}_tris.npy", tris)
    np.save(out_dir / f"{prefix}_uv.npy", uv)
    meta = {
        "blend": blend, "object": ob.name, "verts": int(len(co)), "tris": int(len(tris)),
        "uv_layer": me.uv_layers[0].name,
        "materials": [m.name for m in me.materials],
        "images": [(i.name, list(i.size), i.filepath, i.packed_file is not None) for i in bpy.data.images],
        "custom_normals": bool(me.has_custom_normals),
    }
    (out_dir / f"{prefix}_meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print("EXPORT_OK", prefix, len(co), len(tris))


main()
