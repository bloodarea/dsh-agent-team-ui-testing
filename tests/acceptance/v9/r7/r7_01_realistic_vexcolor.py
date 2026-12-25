"""R7-01 realistic: export per-vertex sampled Color-texture sRGB + UV + normals to npy.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_realistic_vexcolor.py \
      -- <blend> <out_dir> <prefix> [texSize]

Writes <prefix>_vcol.npy (float32 N,3 sRGB), <prefix>_nrm.npy (float32 N,3 world),
<prefix>_uvv.npy (float32 N,2).  Read-only on the .blend.
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np


def srgb(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    blend, out_dir, prefix = a[0], Path(a[1]), a[2]
    tex = int(a[3]) if len(a) > 3 else 2048
    out_dir.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    ob = [o for o in bpy.data.objects if o.type == "MESH"][0]
    me = ob.data
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    nrm = np.empty(n * 3, dtype=np.float32)
    me.vertices.foreach_get("normal", nrm)
    nrm = nrm.reshape(-1, 3)

    img = [i for i in bpy.data.images if i.name.startswith("Color")][0]
    if img.size[0] != tex:
        img.scale(tex, tex)
    px = np.empty(tex * tex * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    px = srgb(px.reshape(tex, tex, 4)[:, :, :3])

    lv = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    uv = np.empty(len(me.loops) * 2, dtype=np.float32)
    me.uv_layers[0].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    first = np.full(n, -1, dtype=np.int64)
    first[lv[::-1]] = np.arange(len(lv) - 1, -1, -1)
    vuv = uv[first].astype(np.float64)
    iu = np.clip((vuv[:, 0] % 1.0) * tex, 0, tex - 1).astype(int)
    iv = np.clip((vuv[:, 1] % 1.0) * tex, 0, tex - 1).astype(int)
    col = px[iv, iu]

    np.save(out_dir / f"{prefix}_vcol.npy", col.astype(np.float32))
    np.save(out_dir / f"{prefix}_nrm.npy", nrm)
    np.save(out_dir / f"{prefix}_uvv.npy", vuv.astype(np.float32))
    print("VCOL_OK", prefix, n, "tex", tex)


main()
