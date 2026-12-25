"""Recompute the fixed-box D04 emission readings from the before/after PNGs.

This is the provenance command for the example numbers in the diagnosis guide.
It reads the pristine probe plus the output of r8_03_repair.py; it never edits
an image or a blend. Use DSH_R8_WORK (or --work) for an isolated replay root.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

from r8_03_baseline import WORK, load, sha


BOXES = {
    'leftCheek': [240, 105, 340, 185],
    'rightCheekControl': [700, 120, 785, 185],
    'chin': [445, 370, 580, 465],
    'upperNeck': [435, 520, 585, 590],
    'lowerNeckControl': [435, 710, 585, 790],
    'leftNeck': [310, 550, 390, 680],
    'rightNeck': [630, 550, 705, 680],
    'lipControl': [470, 224, 565, 274],
}


def median_luma(path):
    arr = load(path).astype(np.float32)
    luma = arr @ np.array([.2126, .7152, .0722], np.float32)
    result = {}
    for name, box in BOXES.items():
        x0, y0, x1, y1 = box
        result[name] = {
            'boxXYXY': box,
            'lumaP05P50P95': np.percentile(luma[y0:y1, x0:x1], [5, 50, 95]).tolist(),
            'lumaMedian': float(np.median(luma[y0:y1, x0:x1])),
        }
    return result, list(arr.shape[:2][::-1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', type=Path, default=WORK)
    ap.add_argument('--before', type=Path)
    ap.add_argument('--after', type=Path)
    ap.add_argument('--out', type=Path)
    args = ap.parse_args()
    work = args.work.resolve()
    before = args.before or work / 'real-probe' / 'neck_closeup_unlit.png'
    after = args.after or work / 'repair-repro' / 'neck_closeup_after_unlit.png'
    out = args.out or work / 'region-probe.json'
    before_data, before_size = median_luma(before)
    after_data, after_size = median_luma(after)
    result = {
        'rule': 'per-box median luma after Pillow RGB conversion; emission images; boxes fixed',
        'before': {'path': str(before), 'sha256': sha(before), 'size': before_size},
        'after': {'path': str(after), 'sha256': sha(after), 'size': after_size},
        'boxes': {name: {
            'boxXYXY': BOXES[name],
            'before': before_data[name], 'after': after_data[name],
            'deltaLumaMedian': after_data[name]['lumaMedian'] - before_data[name]['lumaMedian'],
        } for name in BOXES},
    }
    out.write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps({name: [round(v['before']['lumaMedian'], 2), round(v['after']['lumaMedian'], 2)]
                      for name, v in result['boxes'].items()}, indent=2))
    print('REGION_PROBE', str(out))


if __name__ == '__main__':
    main()
