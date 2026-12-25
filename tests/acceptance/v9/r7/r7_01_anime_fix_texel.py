"""O-05: print the exact texture texels under the band faces, in both linear and sRGB, and
compare them with the rendered band colour.

Blender's image.pixels are linear; the PNG renders are sRGB. Converting both to the same
space is what decides whether the band is "hair-orange texel" or "dark red-brown texel".

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_fix_texel.py -- \
      <merged.blend> <o05_probe.json> <out.json>
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
MERGED, PROBE, OUT = argv[:3]
BODY_END = 4595006
HEAD_END = 7753668
BRIDGE_END = 7754227

probe = json.loads(Path(PROBE).read_text(encoding="utf-8"))
faces = sorted({f["face"] for f in probe["faces"]})


def lin2srgb(c):
    c = np.clip(np.asarray(c, dtype=np.float64), 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


bpy.ops.wm.open_mainfile(filepath=MERGED, load_ui=False, use_scripts=False)
obj = [o for o in bpy.data.objects if o.type == "MESH"][0]
me = obj.data
lt = np.empty(len(me.polygons), dtype=np.int32)
me.polygons.foreach_get("loop_total", lt)
ls = np.empty(len(me.polygons), dtype=np.int32)
me.polygons.foreach_get("loop_start", ls)
mats = np.empty(len(me.polygons), dtype=np.int32)
me.polygons.foreach_get("material_index", mats)
uv = np.empty(len(me.loops) * 2, dtype=np.float32)
me.uv_layers.active.data.foreach_get("uv", uv)
uv = uv.reshape(-1, 2)

imgs = {}
for si, slot in enumerate(obj.material_slots):
    m = slot.material
    img = None
    if m:
        for n in m.node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image and n.image.name.startswith("Color_"):
                img = n.image
                break
    if img is None:
        continue
    w, h = int(img.size[0]), int(img.size[1])
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    imgs[si] = {"name": img.name, "w": w, "h": h, "px": px.reshape(h, w, 4)[:, :, :3]}
    print("[texel] slot", si, img.name, w, h)
    sys.stdout.flush()


def sample(mi, u, v):
    t = imgs.get(int(mi))
    if t is None:
        return None
    x = int(np.clip(u, 0, 0.999999) * t["w"])
    y = int(np.clip(v, 0, 0.999999) * t["h"])
    return t["px"][y, x]


groups = {"body": [], "head": [], "bridge": []}
for f in faces:
    if f <= BODY_END:
        groups["body"].append(f)
    elif f <= HEAD_END:
        groups["head"].append(f)
    elif f <= BRIDGE_END:
        groups["bridge"].append(f)

res = {"schema": "r7-01-anime-o05-texels.v1", "groups": {}}
for name, fl in groups.items():
    lin = []
    srg = []
    uvs = []
    for f in fl:
        s, n = int(ls[f]), int(lt[f])
        mi = int(mats[f])
        for k in range(n):
            u, v = uv[s + k]
            c = sample(mi, float(u), float(v))
            if c is None:
                continue
            lin.append([float(x) for x in c])
            srg.append([float(x) for x in lin2srgb(c)])
            uvs.append([float(u), float(v)])
    if not lin:
        res["groups"][name] = {"faces": len(fl), "note": "no texture"}
        continue
    lin = np.asarray(lin)
    srg = np.asarray(srg)
    res["groups"][name] = {
        "faces": len(fl),
        "cornerTexels": int(len(lin)),
        "linearMedian": [round(float(v), 4) for v in np.median(lin, axis=0)],
        "srgbMedian": [round(float(v) * 255, 1) for v in np.median(srg, axis=0)],
        "linearP10": [round(float(v), 4) for v in np.percentile(lin, 10, axis=0)],
        "linearP90": [round(float(v), 4) for v in np.percentile(lin, 90, axis=0)],
        "uvMedian": [round(float(v), 4) for v in np.median(np.asarray(uvs), axis=0)],
        "uvMin": [round(float(v), 4) for v in np.min(uvs, axis=0)],
        "uvMax": [round(float(v), 4) for v in np.max(uvs, axis=0)],
    }
    print("[texel]", name, json.dumps(res["groups"][name]))
    sys.stdout.flush()

# what IS at the head texture's UV corner (0.762, 0.039)?
t = imgs.get(1)
if t is not None:
    patch = t["px"][int(0.020 * t["h"]):int(0.060 * t["h"]),
                    int(0.740 * t["w"]):int(0.790 * t["w"])]
    res["headTextureUVCorner"] = {
        "uv": [0.762, 0.039],
        "linearMedian": [round(float(v), 4) for v in np.median(patch.reshape(-1, 3), axis=0)],
        "srgbMedian255": [round(float(v) * 255, 1)
                          for v in lin2srgb(np.median(patch.reshape(-1, 3), axis=0))],
        "linearMin": [round(float(v), 4) for v in patch.reshape(-1, 3).min(axis=0)],
        "linearMax": [round(float(v), 4) for v in patch.reshape(-1, 3).max(axis=0)],
    }
    print("[texel] head UV corner", json.dumps(res["headTextureUVCorner"]))

Path(OUT).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print("TEXEL_OK", OUT)
sys.stdout.flush()
