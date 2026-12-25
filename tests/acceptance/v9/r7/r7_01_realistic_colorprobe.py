"""R7-01 realistic: texture-based surface classification probe (read-only).

Samples the mesh Color texture through UVs, converts to sRGB/HSV, and reports
k-means colour clusters with their z / radius distributions so that skin, hair
and cloth can be separated by explicit, reproducible thresholds.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python \
      tests/acceptance/v9/r7/r7_01_realistic_colorprobe.py -- <blend> <out.json> <k>
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np

TEX = 1024


def srgb(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def hsv(rgb):
    r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    mx = rgb.max(axis=1)
    mn = rgb.min(axis=1)
    d = mx - mn
    s = np.where(mx > 1e-6, d / np.maximum(mx, 1e-6), 0.0)
    h = np.zeros_like(mx)
    nz = d > 1e-6
    idx = nz & (mx == r)
    h[idx] = ((g[idx] - b[idx]) / d[idx]) % 6
    idx = nz & (mx == g) & ~(mx == r)
    h[idx] = (b[idx] - r[idx]) / d[idx] + 2
    idx = nz & (mx == b) & ~(mx == r) & ~(mx == g)
    h[idx] = (r[idx] - g[idx]) / d[idx] + 4
    return h * 60.0, s, mx


def kmeans(x, k, iters=40, seed=7):
    rng = np.random.default_rng(seed)
    c = x[rng.choice(len(x), k, replace=False)]
    for _ in range(iters):
        d = ((x[:, None, :] - c[None, :, :]) ** 2).sum(axis=2)
        lab = d.argmin(axis=1)
        for i in range(k):
            m = lab == i
            if m.any():
                c[i] = x[m].mean(axis=0)
    d = ((x[:, None, :] - c[None, :, :]) ** 2).sum(axis=2)
    return c, d.argmin(axis=1)


def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    blend, out, k = a[0], Path(a[1]), int(a[2])
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    ob = [o for o in bpy.data.objects if o.type == "MESH"][0]
    me = ob.data
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3).astype(np.float64)

    img = bpy.data.images["Color_" + ob.name.split("_")[-1]] if ("Color_" + ob.name.split("_")[-1]) in bpy.data.images else None
    if img is None:
        img = [i for i in bpy.data.images if i.name.startswith("Color")][0]
    if img.size[0] != TEX:
        img.scale(TEX, TEX)
    px = np.empty(TEX * TEX * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    px = px.reshape(TEX, TEX, 4)[:, :, :3]
    px_s = srgb(px)

    lv = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    uv = np.empty(len(me.loops) * 2, dtype=np.float32)
    me.uv_layers[0].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    # per-vertex uv = first loop uv
    vuv = np.zeros((n, 2), dtype=np.float64)
    first = np.full(n, -1, dtype=np.int64)
    for i in range(len(lv) - 1, -1, -1):
        first[lv[i]] = i
    vuv = uv[first].astype(np.float64)
    iu = np.clip((vuv[:, 0] % 1.0) * TEX, 0, TEX - 1).astype(int)
    iv = np.clip((vuv[:, 1] % 1.0) * TEX, 0, TEX - 1).astype(int)
    col = px_s[iv, iu]

    hh, ss, vv = hsv(col)
    r = np.sqrt(co[:, 0] ** 2 + co[:, 1] ** 2)
    sub = np.random.default_rng(3).choice(n, min(150000, n), replace=False)
    centers, lab = kmeans(col[sub], k)
    rep = {"file": blend, "verts": int(n), "k": k, "clusters": []}
    for i in range(k):
        m = lab == i
        if not m.any():
            continue
        c = centers[i]
        h, s, v = hsv(np.array([c]))[0][0], hsv(np.array([c]))[1][0], hsv(np.array([c]))[2][0]
        zz = co[sub][m, 2]
        rr = r[sub][m]
        rep["clusters"].append({
            "id": i, "frac": round(float(m.mean()), 4),
            "rgb_srgb": [round(float(x), 3) for x in c],
            "h": round(float(h), 1), "s": round(float(s), 3), "v": round(float(v), 3),
            "z": [round(float(np.percentile(zz, 5)), 3), round(float(np.median(zz)), 3),
                  round(float(np.percentile(zz, 95)), 3)],
            "r": [round(float(np.percentile(rr, 5)), 3), round(float(np.median(rr)), 3),
                  round(float(np.percentile(rr, 95)), 3)],
        })
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    for c in rep["clusters"]:
        print("CLUSTER", c["id"], "frac", c["frac"], "rgb", c["rgb_srgb"], "HSV", c["h"], c["s"], c["v"], "z", c["z"], "r", c["r"])


main()
