"""R5-03 v5 probe: UV layers / texture size / material slots / loose parts + HSV census.

Also reports the GOLD pixel fraction (hue 35-62 deg) of the base-colour texture, which is
the acceptance signal for "did the paint stage actually draw the sunflower".

CLI: blender -b --factory-startup --python-exit-code 1 --python anime_v5_probe.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v5' / 'textured' / 'textured.glb'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v5'


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(SRC))
    objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    o = objs[0]
    me = o.data
    nf = len(me.polygons)
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    lo, hi = co.min(0), co.max(0)

    # loose parts
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.mesh.separate(type='LOOSE')
    bpy.ops.object.mode_set(mode='OBJECT')
    parts = [p for p in bpy.context.scene.objects if p.type == 'MESH']
    part_rows = sorted(({'faces': len(p.data.polygons)} for p in parts), key=lambda r: -r['faces'])

    imgs = [{'name': i.name, 'size': list(i.size)} for i in bpy.data.images if i.size[0] > 0]
    rep = {'source': str(SRC.relative_to(ROOT)), 'objects': len(objs), 'faces': int(nf),
           'uv_layers': len(me.uv_layers), 'materials': [m.name for m in me.materials],
           'images': imgs, 'loose_parts': len(parts),
           'largest_parts': part_rows[:5],
           'bbox': [[round(float(v), 3) for v in lo], [round(float(v), 3) for v in hi]]}

    # HSV census of the base-colour texture
    if imgs:
        img = next(i for i in bpy.data.images if i.size[0] > 0)
        w, h = img.size
        buf = np.empty(w * h * img.channels, dtype=np.float32)
        img.pixels.foreach_get(buf)
        rgb = buf.reshape(h, w, img.channels)[..., :3]
        rgb8 = np.clip(rgb, 0, 1)
        mx = rgb8.max(axis=2)
        mn = rgb8.min(axis=2)
        d = np.maximum(mx - mn, 1e-6)
        r, g, b = rgb8[..., 0], rgb8[..., 1], rgb8[..., 2]
        hue = np.zeros_like(mx)
        m1 = mx == r
        hue[m1] = ((g[m1] - b[m1]) / d[m1]) % 6
        m2 = (mx == g) & (~m1)
        hue[m2] = (b[m2] - r[m2]) / d[m2] + 2
        m3 = (mx == b) & (~m1) & (~m2)
        hue[m3] = (r[m3] - g[m3]) / d[m3] + 4
        hue *= 60
        sat = d / np.maximum(mx, 1e-6)
        val = mx
        gold = (hue >= 35) & (hue <= 62) & (sat > 0.45) & (val > 0.35)
        orange = (hue >= 15) & (hue < 35) & (sat > 0.45) & (val > 0.35)
        rep['hsv_census'] = {
            'pixels': int(hue.size),
            'gold_35_62_sat_gt_045_val_gt_035': {'pixels': int(gold.sum()),
                                                 'fraction': round(float(gold.mean()), 6)},
            'orange_15_35': {'pixels': int(orange.sum()), 'fraction': round(float(orange.mean()), 6)},
            'hue_percentiles': [round(float(np.percentile(hue, p)), 2) for p in (5, 25, 50, 75, 95)],
            'sat_percentiles': [round(float(np.percentile(sat, p)), 3) for p in (5, 50, 95)],
            'note': 'v2/v3 的 2048² 贴图里 gold 占比约 0.095%（就是目标要显著超过的基线）',
        }
        # save the texture for the record
        img.filepath_raw = str(OUT / 'basecolor_texture.png')
        img.file_format = 'PNG'
        try:
            img.save()
        except Exception:
            pass
    (OUT / 'probe.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
    print('V5_PROBE_OK ' + json.dumps({'faces': rep['faces'], 'uv': rep['uv_layers'],
                                       'images': imgs, 'parts': rep['loose_parts'],
                                       'gold': rep.get('hsv_census', {}).get('gold_35_62_sat_gt_045_val_gt_035')}))


if __name__ == '__main__':
    main()
