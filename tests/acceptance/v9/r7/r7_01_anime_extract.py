"""R7-01 anime: extract per-loop UVs and export packed textures from one tripo .blend.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_extract.py -- <blend> <out_prefix>

Writes:
  <out_prefix>.loopuv.npy   (nloops, 2) float32
  <out_prefix>.tex/<image name>.png  (packed 4K textures exported as PNG)
  <out_prefix>.tex.json     texture manifest
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    blend = argv[0]
    prefix = Path(argv[1])
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    ob = [o for o in bpy.data.objects if o.type == "MESH"][0]
    me = ob.data
    nl = len(me.loops)
    uv = np.empty(nl * 2, dtype=np.float32)
    me.uv_layers.active.data.foreach_get("uv", uv)
    np.save(str(prefix) + ".loopuv.npy", uv.reshape(-1, 2))

    texdir = Path(str(prefix) + ".tex")
    texdir.mkdir(parents=True, exist_ok=True)
    manifest = []
    for im in bpy.data.images:
        if im.size[0] == 0:
            continue
        safe = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in im.name)
        p = texdir / (safe + ".png")
        im.filepath_raw = str(p.resolve())
        im.file_format = "PNG"
        im.save()
        manifest.append({"name": im.name, "file": str(p), "size": list(im.size),
                          "colorspace": im.colorspace_settings.name})
    (Path(str(prefix) + ".tex.json")).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print("EXTRACT_OK loops", nl, "textures", len(manifest))
    sys.stdout.flush()


main()
