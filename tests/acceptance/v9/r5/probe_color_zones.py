"""Probe: k-means of base-colour texture sampled at polygon UV centroids (both targets)."""
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
GLBS = {'realistic': ROOT / 'tests/acceptance/evidence/v9/bodies/r3/realistic-paint/textured.glb',
        'anime': ROOT / 'tests/acceptance/evidence/v9/bodies/r3/anime-paint/textured.glb'}


def main():
    out = {}
    for t, glb in GLBS.items():
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(glb))
        obj = next(o for o in bpy.context.scene.objects if o.type == 'MESH')
        me = obj.data
        img = next(i for i in bpy.data.images if i.size[0] > 0)
        w, h = img.size
        buf = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(buf)
        tex = buf.reshape(h, w, 4)[:, :, :3]
        uvl = me.uv_layers.active.data
        cols = []
        for p in me.polygons:
            us = [uvl[i].uv[0] for i in range(p.loop_start, p.loop_start + p.loop_total)]
            vs = [uvl[i].uv[1] for i in range(p.loop_start, p.loop_start + p.loop_total)]
            u = sum(us) / len(us) % 1.0
            v = sum(vs) / len(vs) % 1.0
            x = min(w - 1, max(0, int(u * w)))
            y = min(h - 1, max(0, int(v * h)))
            cols.append(tex[y, x])
        cols = np.array(cols)
        rng = np.random.default_rng(0)
        idx = rng.choice(len(cols), 8, replace=False)
        cent = cols[idx].astype(float)
        for _ in range(25):
            d = ((cols[:, None, :] - cent[None, :, :]) ** 2).sum(2)
            lab = d.argmin(1)
            for j in range(8):
                m = lab == j
                if m.any():
                    cent[j] = cols[m].mean(0)
        d = ((cols[:, None, :] - cent[None, :, :]) ** 2).sum(2)
        lab = d.argmin(1)
        shares = [round(float((lab == j).mean()), 3) for j in range(8)]
        out[t] = {'centers': [[round(float(x), 3) for x in c] for c in cent], 'shares': shares}
        print('SAMPLE', t, json.dumps(out[t]))
    (ROOT / 'tests/acceptance/evidence/v9/r5-materials/color-probe.json').write_text(
        json.dumps(out, indent=2), encoding='utf-8')


main()
