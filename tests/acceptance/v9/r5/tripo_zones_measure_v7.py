"""R5-02 head v7: quantitative acceptance for the shadow band and the lip colour.

  * cheek / forehead mean-luma ratio  (a hard key light makes the cheek much darker)
  * p90/p10 luma inside the cheek patch (local contrast of the shadow band)
  * lip mean RGB for v6, v7 and the user reference dc05 (approximate ROI on the plate)

CLI: python -B tripo_zones_measure_v7.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
RUNS = ROOT / 'tests/acceptance/runs'
OUT = RUNS / 'v9-r5-material-head-v7'
REF = ROOT / 'docs/internal/blender-agent/v9-input' / '\u65b0\u5efa\u6587\u4ef6\u5939' / \
      'dc05a842-6f07-4251-a88e-e794200e6d9b.webp'

PATCHES = {
    'forehead': (0.470, 0.305, 0.530, 0.335),
    'cheek_L': (0.315, 0.495, 0.395, 0.565),
    'cheek_R': (0.610, 0.495, 0.690, 0.565),
    'chin': (0.455, 0.760, 0.545, 0.800),
    'lip': (0.420, 0.660, 0.590, 0.700),
}
LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def patch_stats(im, box):
    W, H = im.size
    a = np.asarray(im.crop((int(box[0] * W), int(box[1] * H), int(box[2] * W), int(box[3] * H))),
                   dtype=np.float32) / 255.0
    luma = a @ LUMA
    p10, p90 = np.percentile(luma, 10), np.percentile(luma, 90)
    return {'mean_luma': round(float(luma.mean()), 4),
            'mean_rgb': [round(float(v), 4) for v in a.reshape(-1, 3).mean(axis=0)],
            'p10': round(float(p10), 4), 'p90': round(float(p90), 4),
            'p90_over_p10': round(float(p90 / max(p10, 1e-4)), 3)}


def main():
    out = {'patches': PATCHES, 'versions': {}}
    for v in ('v6', 'v7'):
        for light in ('neutral', 'warm'):
            p = RUNS / f'v9-r5-material-head-{v}' / f'mat_{light}_face.png'
            if not p.exists():
                continue
            im = Image.open(p).convert('RGB')
            st = {k: patch_stats(im, box) for k, box in PATCHES.items()}
            fh = st['forehead']['mean_luma']
            cheek = 0.5 * (st['cheek_L']['mean_luma'] + st['cheek_R']['mean_luma'])
            out['versions'][f'{v}_{light}'] = {
                'patches': st,
                'cheek_over_forehead': round(float(cheek / max(fh, 1e-4)), 4),
                'chin_over_forehead': round(float(st['chin']['mean_luma'] / max(fh, 1e-4)), 4),
            }
    if REF.exists():
        im = Image.open(REF).convert('RGB')
        W, H = im.size
        # the plate is a portrait: lips sit at ~ (0.46..0.55, 0.655..0.685) of the frame
        box = (0.455, 0.650, 0.555, 0.690)
        a = np.asarray(im.crop((int(box[0] * W), int(box[1] * H), int(box[2] * W), int(box[3] * H))),
                       dtype=np.float32) / 255.0
        rgb = a.reshape(-1, 3)
        # drop the skin pixels: keep the most saturated 40 % (the lips)
        sat = rgb.max(axis=1) - rgb.min(axis=1)
        keep = sat >= np.percentile(sat, 60)
        out['reference_dc05_lip'] = {'box': box, 'mean_rgb_all': [round(float(v), 4) for v in rgb.mean(axis=0)],
                                     'mean_rgb_saturated40': [round(float(v), 4) for v in rgb[keep].mean(axis=0)],
                                     'note': 'ROI 是近似人工框选（参考图与渲染构图不同），只用于量级对照'}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'shadow_and_lip.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    for k, v in out['versions'].items():
        print('%-14s cheek/forehead %.3f  chin/forehead %.3f  lip RGB %s' % (
            k, v['cheek_over_forehead'], v['chin_over_forehead'], v['patches']['lip']['mean_rgb']))
    if 'reference_dc05_lip' in out:
        print('reference dc05 lip RGB', out['reference_dc05_lip']['mean_rgb_saturated40'])


if __name__ == '__main__':
    main()
