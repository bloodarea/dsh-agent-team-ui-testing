"""R5-03 v7 step 1: sample the anchor colours from the reference plate (ROI + picking rule).

Annotation-style picking on the existing plate, no generation:
  hair   : median of a patch on the orange hair mass
  skin   : median of a patch on the cheek
  dress  : BRIGHTEST pixel inside the white shoulder ROI
  ribbon : DARKEST pixel inside the black-ribbon ROI
  flower : MOST SATURATED pixel inside the sunflower ROI
  pupil  : DARKEST pixel inside the eye ROI

CLI: python -B anime_v7_anchors.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
REF = ROOT / 'docs/internal/blender-agent/v9-input' / '\u65b0\u5efa\u6587\u4ef6\u5939 (2)' / \
      '41f2028a-f8a2-4059-a2d9-805aab28ecb5.webp'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v7'

# roi = (u0, v0, u1, v1) in image fractions; rule decides which pixel inside becomes the anchor
PICKS = {
    'hair':   {'roi': (0.27, 0.16, 0.34, 0.24), 'rule': 'median'},
    'skin':   {'roi': (0.46, 0.56, 0.54, 0.64), 'rule': 'median'},
    'dress':  {'roi': (0.66, 0.80, 0.80, 0.92), 'rule': 'brightest'},
    'ribbon': {'roi': (0.88, 0.33, 0.99, 0.55), 'rule': 'darkest'},
    'flower': {'roi': (0.83, 0.19, 0.95, 0.31), 'rule': 'most_saturated'},
    'pupil':  {'roi': (0.32, 0.41, 0.40, 0.48), 'rule': 'darkest'},
}


def srgb_to_lab(rgb):
    c = np.asarray(rgb, dtype=np.float64)
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    M = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = M @ lin
    wp = np.array([0.95047, 1.0, 1.08883])
    t = xyz / wp
    f = np.where(t > 0.008856, np.cbrt(t), 7.787 * t + 16.0 / 116.0)
    return [round(float(116 * f[1] - 16), 2), round(float(500 * (f[0] - f[1])), 2),
            round(float(200 * (f[1] - f[2])), 2)]


def main():
    im = Image.open(REF).convert('RGB')
    W, H = im.size
    a = np.asarray(im, dtype=np.float32) / 255.0
    anchors = {}
    for name, spec in PICKS.items():
        u0, v0, u1, v1 = spec['roi']
        x0, x1 = int(u0 * W), int(u1 * W)
        y0, y1 = int(v0 * H), int(v1 * H)
        patch = a[y0:y1, x0:x1].reshape(-1, 3)
        lum = patch @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
        sat = patch.max(axis=1) - patch.min(axis=1)
        if spec['rule'] == 'median':
            rgb = np.median(patch, axis=0)
            idx = -1
        elif spec['rule'] == 'brightest':
            sel = lum >= np.percentile(lum, 90)
            rgb = np.median(patch[sel], axis=0)
            idx = -1
        elif spec['rule'] == 'darkest':
            sel = lum <= np.percentile(lum, 8)
            rgb = np.median(patch[sel], axis=0)
            idx = -1
        else:  # most_saturated -> median of the most saturated 15 %
            sel = sat >= np.percentile(sat, 85)
            rgb = np.median(patch[sel], axis=0)
            idx = -1
        anchors[name] = {'roi': [u0, v0, u1, v1], 'rule': spec['rule'],
                         'roi_px': [x1 - x0, y1 - y0],
                         'srgb': [round(float(c), 4) for c in rgb],
                         'hex': '#%02X%02X%02X' % tuple(int(round(float(c) * 255)) for c in rgb),
                         'lab': srgb_to_lab(rgb)}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'anchors.json').write_text(json.dumps(
        {'reference': str(REF.relative_to(ROOT)),
         'method': 'ROI + deterministic picking rule on the existing plate (annotation, no generation)',
         'anchors': anchors}, ensure_ascii=False, indent=2), encoding='utf-8')
    for k, v in anchors.items():
        print('  %-7s %s  srgb %s  lab %s  (%s)' % (k, v['hex'], v['srgb'], v['lab'], v['rule']))


if __name__ == '__main__':
    main()

