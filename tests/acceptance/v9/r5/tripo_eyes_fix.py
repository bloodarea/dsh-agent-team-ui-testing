"""R5 target inspection - calibrate eye anchors from the closeup render.

The first automatic pass (probe_front) locked onto the brow / top rim instead of the
iris, which put the eye line ~0.21 model units too high.  This pass measures the two
iris blobs directly on tex_face_closeup.png (they are unambiguous there) and converts
back through the known ortho camera of that shot.

Run with the gen3d conda python:
  F:\\conda-envs\\gen3d\\Scripts\\python.exe -B tripo_eyes_fix.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-tripo-inspect-v1'


def main():
    rig = json.loads((OUT / 'render_rig.json').read_text(encoding='utf-8'))
    fc = rig['face_closeup']
    S = fc['ortho_scale']
    cx, cy, cz = fc['center']
    img = cv2.imread(str(OUT / 'tex_face_closeup.png'), cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    v, s = hsv[..., 2].astype(np.int16), hsv[..., 1].astype(np.int16)
    hh = hsv[..., 0].astype(np.int16)

    # irises: warm + mid-dark, lower half of the crop (eyes sit low in this framing)
    mask = ((hh > 5) & (hh < 30) & (s > 70) & (v > 25) & (v < 150)).astype(np.uint8)
    mask[:int(h * 0.55)] = 0
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    n, lab, stats, cent = cv2.connectedComponentsWithStats(mask, 8)
    blobs = []
    for i in range(1, n):
        a = int(stats[i, cv2.CC_STAT_AREA])
        if a < 400:
            continue
        blobs.append({'cx': float(cent[i][0]), 'cy': float(cent[i][1]), 'area': a,
                      'w': int(stats[i, cv2.CC_STAT_WIDTH]), 'h': int(stats[i, cv2.CC_STAT_HEIGHT])})
    blobs.sort(key=lambda r: -r['area'])
    out = {'from': 'tex_face_closeup.png', 'camera': fc, 'blobs': blobs[:8]}
    if len(blobs) >= 2:
        a, b = sorted(blobs[:2], key=lambda r: r['cx'])
        ipd_px = b['cx'] - a['cx']
        ipd = ipd_px / w * S
        eye_px = ((a['cx'] + b['cx']) / 2, (a['cy'] + b['cy']) / 2)
        ez = cz + (0.5 - eye_px[1] / h) * S
        ex = cx + ((eye_px[0] / w) - 0.5) * S      # == camera-right axis (Y at az=90)
        out['eyes'] = {'ipd_model': round(float(ipd), 4), 'ipd_px': round(float(ipd_px), 2),
                       'eye_line_z': round(float(ez), 4), 'camera_right_offset': round(float(ex), 4),
                       'iris_diameter_model': round(float((a['w'] + b['w']) / 2 / w * S), 4),
                       'eye_center_model': [round(float(cx), 4), round(float(cy), 4), round(float(ez), 4)]}
        vis = img.copy()
        for e in (a, b):
            cv2.circle(vis, (int(e['cx']), int(e['cy'])), int(max(e['w'], e['h']) / 2), (0, 0, 255), 5)
        cv2.imwrite(str(OUT / 'closeup_eyes_marked.png'), vis)
        (OUT / 'eye_anchors_v2.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
        print('TRIPO_EYES_V2 ' + json.dumps(out['eyes']))
    else:
        print('TRIPO_EYES_V2_FAIL', json.dumps(blobs[:5]))


if __name__ == '__main__':
    main()
