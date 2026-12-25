"""Collar top edge from the body texture, restricted to the neck ring (no hair streak)."""
import json
import sys
from pathlib import Path

import bpy
import numpy as np

a = sys.argv[sys.argv.index("--") + 1:]
BLEND, WORK = a[0], a[1]
bpy.ops.wm.open_mainfile(filepath=BLEND, load_ui=False, use_scripts=False)
ob = [o for o in bpy.data.objects if o.type == 'MESH'][0]
me = ob.data
co = np.empty(len(me.vertices) * 3, dtype=np.float64)
me.vertices.foreach_get("co", co)
co = co.reshape(-1, 3)
uv = np.empty(len(me.loops) * 2, dtype=np.float64)
me.uv_layers.active.data.foreach_get("uv", uv)
uv = uv.reshape(-1, 2)
vidx = np.empty(len(me.loops), dtype=np.int32)
me.loops.foreach_get("vertex_index", vidx)
vuv = np.zeros((len(co), 2))
vuv[vidx] = uv
img = None
for n in me.materials[0].node_tree.nodes:
    if n.type == 'TEX_IMAGE':
        img = n.image
        break
W, H = img.size
buf = np.empty(W * H * 4, dtype=np.float32)
img.pixels.foreach_get(buf)
tex = buf.reshape(H, W, 4)[:, :, :3]
px = np.clip((vuv[:, 0] % 1.0) * (W - 1), 0, W - 1).astype(np.int32)
py = np.clip((vuv[:, 1] % 1.0) * (H - 1), 0, H - 1).astype(np.int32)
col = tex[py, px]
srgb = np.where(col <= 0.0031308, col * 12.92, 1.055 * np.power(np.clip(col, 0, None), 1 / 2.4) - 0.055)
mx = srgb.max(axis=1)
mn = srgb.min(axis=1)
sat = (mx - mn) / np.maximum(mx, 1e-6)
shirt = (mx > 0.70) & (sat < 0.16)
r = np.hypot(co[:, 0], co[:, 1])
ring = (r > 0.045) & (r < 0.115)
zs = np.arange(0.24, 0.42, 0.004)
rows = []
for z in zs:
    m = ring & shirt & (co[:, 2] >= z) & (co[:, 2] < z + 0.004)
    rows.append((round(float(z), 3), int(m.sum())))
for z, n in rows:
    print(f"  z={z:+.3f} shirt_in_ring={n}")
counts = np.array([n for _, n in rows])
zs = np.array([z for z, _ in rows])
top = None
for i in range(len(zs) - 1, 0, -1):
    if counts[i] >= 40:
        top = float(zs[i])
        break
out = {"collar_top_z": top, "ring": [0.045, 0.115], "shirt_rule": "sRGB max>0.70 and sat<0.16",
       "counts": {f"{z:+.3f}": n for z, n in rows}}
Path(WORK, "collar_z.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
print("COLLAR_TOP", top)
