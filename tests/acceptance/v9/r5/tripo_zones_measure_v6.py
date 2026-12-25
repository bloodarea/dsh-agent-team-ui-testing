"""R5-02 head v6: pixel-level acceptance for the bangs ROI.

Counts the fraction of DARK pixels (luma < 0.15) inside a fixed bangs rectangle on
mat_neutral_face.png for every available version, so the "black blob is gone" claim is a
number, not an eyeball judgement.  Same camera for all versions, so the rectangle is
comparable across runs.

CLI:  python -B tripo_zones_measure_v6.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
RUNS = ROOT / 'tests/acceptance/runs'
OUT = RUNS / 'v9-r5-material-head-v6'
# bangs band: below the crown, above the brow line (fractions of the 1100x1100 render)
ROI = {'x0': 0.245, 'x1': 0.715, 'y0': 0.205, 'y1': 0.300}
DARK_LUMA = 0.15


def measure(path, roi=ROI):
    im = Image.open(path).convert('RGB')
    W, H = im.size
    box = (int(roi['x0'] * W), int(roi['y0'] * H), int(roi['x1'] * W), int(roi['y1'] * H))
    a = np.asarray(im.crop(box), dtype=np.float32) / 255.0
    # Rec.709 luma on the display-referred sRGB values
    luma = a @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    dark = luma < DARK_LUMA
    return {'path': str(Path(path).relative_to(ROOT)), 'roi_px': [box[2] - box[0], box[3] - box[1]],
            'dark_fraction': round(float(dark.mean()), 5),
            'dark_px': int(dark.sum()), 'total_px': int(dark.size),
            'mean_luma': round(float(luma.mean()), 4)}


def main():
    res = {}
    for v in ('v1', 'v2', 'v3', 'v4', 'v5', 'v6'):
        p = RUNS / f'v9-r5-material-head-{v}' / 'mat_neutral_face.png'
        if p.exists():
            res[v] = measure(p)
    out = {'roi': ROI, 'dark_luma_threshold': DARK_LUMA, 'versions': res}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'bangs_dark_ratio.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    for v, r in res.items():
        print('  %-3s dark %.4f%%  (%d / %d px)  mean_luma %.4f' % (
            v, r['dark_fraction'] * 100, r['dark_px'], r['total_px'], r['mean_luma']))
    if 'v4' in res and 'v6' in res:
        d4, d6 = res['v4']['dark_fraction'], res['v6']['dark_fraction']
        drop = (d4 - d6) / d4 if d4 else 0.0
        print('DROP_v4_to_v6 %.4f (target >= 0.80)' % drop)
        out['drop_v4_to_v6'] = round(float(drop), 4)
        out['pass'] = bool(drop >= 0.80)
        (OUT / 'bangs_dark_ratio.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
