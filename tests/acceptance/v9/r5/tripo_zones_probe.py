"""R5-02 head material zones - probe the per-face colour / ORM distributions.

Samples the Color (8192^2 sRGB) and ORM (4096^2 Non-Color) textures at every face's
UV centroid (subsampled for speed) so the zoning thresholds are data-driven.

CLI:
  blender -b --factory-startup --python-exit-code 1 --python tripo_zones_probe.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_head.blend'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v1'


def img_array(img):
    w, h = img.size
    buf = np.empty(w * h * img.channels, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape(h, w, img.channels)


def srgb_to_linear(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(SRC))
    obj = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
    me = obj.data
    nf = len(me.polygons)
    nl = len(me.loops)

    uv = np.empty(nl * 2, dtype=np.float32)
    me.uv_layers[0].data.foreach_get('uv', uv)
    uv = uv.reshape(-1, 2)
    loop_start = np.empty(nf, dtype=np.int32)
    loop_total = np.empty(nf, dtype=np.int32)
    me.polygons.foreach_get('loop_start', loop_start)
    me.polygons.foreach_get('loop_total', loop_total)

    # face UV centroid (Py3 loops are small: 3 or 4)
    fu = np.zeros(nf, dtype=np.float32)
    fv = np.zeros(nf, dtype=np.float32)
    for k in range(int(loop_total.max())):
        m = loop_total > k
        idx = loop_start[m] + k
        fu[m] += uv[idx, 0]
        fv[m] += uv[idx, 1]
    fu /= loop_total
    fv /= loop_total

    col = bpy.data.images['Color_20b5c646-9306-4972-91ba-9f683e855b3a']
    normal = bpy.data.images['NormalGL_20b5c646-9306-4972-91ba-9f683e855b3a']
    orm = bpy.data.images['ORM_20b5c646-9306-4972-91ba-9f683e855b3a']
    C = img_array(col)
    O = img_array(orm)
    ch, cw = C.shape[0], C.shape[1]
    oh, ow = O.shape[0], O.shape[1]

    step = max(1, nf // 300000)
    sel = np.arange(0, nf, step)
    px = np.clip((fu[sel] % 1.0) * (cw - 1), 0, cw - 1).astype(np.int32)
    py = np.clip((fv[sel] % 1.0) * (ch - 1), 0, ch - 1).astype(np.int32)
    rgb = C[py, px, :3]
    alpha = C[py, px, 3] if C.shape[2] > 3 else np.ones(len(sel), dtype=np.float32)
    ox = np.clip((fu[sel] % 1.0) * (ow - 1), 0, ow - 1).astype(np.int32)
    oy = np.clip((fv[sel] % 1.0) * (oh - 1), 0, oh - 1).astype(np.int32)
    orm_s = O[oy, ox, :3]

    lin = srgb_to_linear(rgb)
    lum = lin @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    out = {
        'faces': int(nf), 'sampled': int(len(sel)),
        'images': {'color': list(col.size), 'orm': list(orm.size), 'normal': list(normal.size)},
        'alpha': {'min': float(alpha.min()), 'max': float(alpha.max()),
                  'frac_lt_0.99': float((alpha < 0.99).mean())},
        'orm': {'R_ao': [float(np.percentile(orm_s[:, 0], p)) for p in (1, 10, 50, 90, 99)],
                'G_rough': [float(np.percentile(orm_s[:, 1], p)) for p in (1, 10, 50, 90, 99)],
                'B_metal': [float(np.percentile(orm_s[:, 2], p)) for p in (1, 10, 50, 90, 99)],
                'frac_metal_gt_0.5': float((orm_s[:, 2] > 0.5).mean())},
        'luminance': [float(np.percentile(lum, p)) for p in (1, 5, 10, 25, 50, 75, 90, 95, 99)],
        'saturation': [float(np.percentile((rgb.max(1) - rgb.min(1)), p)) for p in (1, 10, 50, 90, 99)],
    }
    # crude colour clusters: round to 32 steps
    q = (np.clip(rgb, 0, 1) * 8).astype(np.int32)
    key = q[:, 0] * 64 + q[:, 1] * 8 + q[:, 2]
    vals, counts = np.unique(key, return_counts=True)
    order = np.argsort(counts)[::-1][:12]
    clusters = []
    for i in order:
        k = int(vals[i])
        r, g, b = k // 64, (k // 8) % 8, k % 8
        clusters.append({'rgb8': [r / 8 + 0.06, g / 8 + 0.06, b / 8 + 0.06],
                         'share': round(float(counts[i] / counts.sum()), 4)})
    out['colour_clusters_srgb'] = clusters

    (OUT / 'probe.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    print('ZONE_PROBE_OK ' + json.dumps({k: out[k] for k in ('faces', 'alpha', 'orm', 'luminance')}))


if __name__ == '__main__':
    main()
