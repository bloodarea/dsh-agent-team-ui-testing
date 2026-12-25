"""R7-01 anime: per-vertex colour-class probe from the Color texture (UV sample).

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_color_probe.py -- <blend> <out_prefix>

Writes <out_prefix>.json and <out_prefix>.cls.npy (uint8 per-vertex class:
 0 unknown, 1 skin, 2 hair, 3 cloth).
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np


def rgb_to_hsv(r, g, b):
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    df = mx - mn
    s = np.where(mx > 1e-6, df / np.maximum(mx, 1e-6), 0.0)
    h = np.zeros_like(mx)
    m = df > 1e-6
    rc = np.where(m, (mx - r) / np.maximum(df, 1e-9), 0)
    gc = np.where(m, (mx - g) / np.maximum(df, 1e-9), 0)
    bc = np.where(m, (mx - b) / np.maximum(df, 1e-9), 0)
    h = np.where(mx == r, bc - gc, np.where(mx == g, 2.0 + rc - bc, 4.0 + gc - rc))
    h = (h / 6.0) % 1.0
    return h, s, mx


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    blend = argv[0]
    prefix = Path(argv[1])
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    ob = [o for o in bpy.data.objects if o.type == "MESH"][0]
    me = ob.data
    nv = len(me.vertices)
    nl = len(me.loops)
    co = np.empty(nv * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)

    img = None
    for im in bpy.data.images:
        if im.name.startswith("Color_"):
            img = im
            break
    if img is None:
        img = bpy.data.images[0]
    w, h = int(img.size[0]), int(img.size[1])
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    px = px.reshape(-1, 4)

    uv = np.empty(nl * 2, dtype=np.float32)
    me.uv_layers.active.data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    lv = np.empty(nl, dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)

    ix = np.clip((uv[:, 0] * w).astype(np.int64) % w, 0, w - 1)
    iy = np.clip((uv[:, 1] * h).astype(np.int64) % h, 0, h - 1)
    col = px[iy * w + ix, :3]

    acc = np.zeros((nv, 3), dtype=np.float64)
    cnt = np.zeros(nv, dtype=np.float64)
    np.add.at(acc, lv, col)
    np.add.at(cnt, lv, 1.0)
    vcol = (acc / np.maximum(cnt, 1)[:, None]).astype(np.float32)
    vcol[cnt == 0] = 0.5

    hh, ss, vv = rgb_to_hsv(vcol[:, 0], vcol[:, 1], vcol[:, 2])
    # classes: hair = orange strong saturation, skin = light warm low-mid sat, cloth = low sat
    hair = (ss > 0.35) & (hh > 0.01) & (hh < 0.10) & (vv > 0.25)
    skin = (~hair) & (ss > 0.06) & (ss <= 0.35) & (hh > 0.01) & (hh < 0.12) & (vv > 0.55)
    cloth = (ss <= 0.10) & (vv > 0.55)
    cls = np.zeros(nv, dtype=np.uint8)
    cls[skin] = 1
    cls[hair] = 2
    cls[cloth] = 3

    np.save(str(prefix) + ".cls.npy", cls)
    rep = {
        "file": blend, "verts": int(nv), "image": [w, h],
        "class_counts": {"unknown": int((cls == 0).sum()), "skin": int(skin.sum()), "hair": int(hair.sum()),
                          "cloth": int(cloth.sum())},
        "mean_color": {"skin": [round(float(x), 3) for x in vcol[skin].mean(axis=0)] if skin.any() else None,
                       "hair": [round(float(x), 3) for x in vcol[hair].mean(axis=0)] if hair.any() else None,
                       "cloth": [round(float(x), 3) for x in vcol[cloth].mean(axis=0)] if cloth.any() else None},
    }
    rows = []
    zs = co[:, 2]
    for z0 in np.arange(0.20, 0.50, 0.02):
        m = (zs >= z0) & (zs < z0 + 0.02)
        r = {"z0": round(float(z0), 2), "n": int(m.sum())}
        for name, mask in (("skin", skin), ("hair", hair), ("cloth", cloth)):
            mm = m & mask
            if mm.any():
                c = co[mm]
                r[name] = int(mm.sum())
                r[name + "_x"] = [round(float(c[:, 0].min()), 3), round(float(c[:, 0].max()), 3)]
                r[name + "_y"] = [round(float(c[:, 1].min()), 3), round(float(c[:, 1].max()), 3)]
        rows.append(r)
    rep["z_rows"] = rows
    Path(str(prefix) + ".json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print("COLOR_OK", json.dumps(rep["class_counts"]))
    sys.stdout.flush()


main()
