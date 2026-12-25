"""R5 target inspection - locate the eyes on the Tripo head from the front probe render.

Image -> model mapping (ortho camera, square, principal point at the centre):
    x_model = (px/ N - 0.5) * ortho_scale + cx
    z_model = (0.5 - py / N) * ortho_scale + cz

Detection: dark round blobs (pupil / iris ring) inside the central face band, paired
across the midline with similar size and height.  Writes eye_anchors.json + a marker
preview so the numbers can be checked against the picture.

Run with the gen3d conda python (cv2):
  F:\\conda-envs\\gen3d\\Scripts\\python.exe -B tripo_eyes.py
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
    rig = json.loads((OUT / 'probe_rig.json').read_text(encoding='utf-8'))
    N = rig['resolution'][0]
    S = rig['ortho_scale']
    cx, cy, cz = rig['center']
    img = cv2.imread(str(OUT / 'probe_front.png'), cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    v = hsv[..., 2].astype(np.int16)
    s = hsv[..., 1].astype(np.int16)

    # search only the upper-middle of the head (eyes are never in the lower third)
    y0, y1 = int(h * 0.20), int(h * 0.55)
    x0, x1 = int(w * 0.22), int(w * 0.78)
    roi = np.zeros_like(img)
    roi[y0:y1, x0:x1] = 1
    dark = ((v < 90) & (roi[..., 0] > 0)).astype(np.uint8)
    dark = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))

    n, lab, stats, cent = cv2.connectedComponentsWithStats(dark, 8)
    cands = []
    for i in range(1, n):
        a = int(stats[i, cv2.CC_STAT_AREA])
        if a < 120 or a > 20000:
            continue
        bw, bh = int(stats[i, cv2.CC_STAT_WIDTH]), int(stats[i, cv2.CC_STAT_HEIGHT])
        if bh == 0:
            continue
        ar = bw / bh
        if not (0.45 <= ar <= 2.4):
            continue
        cands.append({'cx': float(cent[i][0]), 'cy': float(cent[i][1]), 'area': a,
                      'w': bw, 'h': bh, 'ar': round(ar, 2)})
    cands.sort(key=lambda r: -r['area'])

    mid = w / 2.0
    best = None
    for i in range(len(cands)):
        for j in range(i + 1, len(cands)):
            a, b = cands[i], cands[j]
            if (a['cx'] - mid) * (b['cx'] - mid) >= 0:
                continue
            ra, rb = max(a['w'], a['h']) / 2, max(b['w'], b['h']) / 2
            if min(ra, rb) / max(ra, rb) < 0.7:
                continue
            dy = abs(a['cy'] - b['cy'])
            if dy > 0.8 * max(ra, rb):
                continue
            score = (ra + rb) / (1 + dy)
            if best is None or score > best[0]:
                best = (score, a, b)

    res = {'probe': 'probe_front.png', 'resolution': [w, h], 'ortho_scale': S,
           'candidates': cands[:10]}
    if best:
        a, b = best[1], best[2]
        eye_px_mid = ((a['cx'] + b['cx']) / 2, (a['cy'] + b['cy']) / 2)
        ipd_px = abs(a['cx'] - b['cx'])
        ipd = ipd_px / w * S
        # screen basis for an ortho camera at azimuth a: right = (cos a, sin a, 0), up = +Z
        fa = float(rig.get('front_az', 0.0))
        import math
        u = ((eye_px_mid[0] / w) - 0.5) * S
        v = (0.5 - (eye_px_mid[1] / h)) * S
        ex = cx + u * math.cos(math.radians(fa))
        ey = cy + u * math.sin(math.radians(fa))
        ez = cz + v
        res['eyes'] = {'left_px': [round(a['cx'], 1), round(a['cy'], 1)],
                       'right_px': [round(b['cx'], 1), round(b['cy'], 1)],
                       'ipd_px': round(float(ipd_px), 2), 'ipd_model': round(float(ipd), 4),
                       'eye_center_model': [round(float(ex), 4), round(float(ey), 4), round(float(ez), 4)],
                       'front_az': fa,
                       'eye_radius_px': round(float((max(a['w'], a['h']) + max(b['w'], b['h'])) / 4), 2)}
        vis = img.copy()
        for e in (a, b):
            cv2.circle(vis, (int(e['cx']), int(e['cy'])), int(max(e['w'], e['h']) / 2), (0, 0, 255), 4)
            cv2.drawMarker(vis, (int(e['cx']), int(e['cy'])), (0, 255, 0), cv2.MARKER_CROSS, 50, 4)
        cv2.imwrite(str(OUT / 'probe_eyes_marked.png'),
                    cv2.resize(vis[int(h * 0.15):int(h * 0.62), int(w * 0.18):int(w * 0.82)], None, fx=0.85, fy=0.85))
        (OUT / 'eye_anchors.json').write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding='utf-8')
        print('TRIPO_EYES_OK ' + json.dumps({k: res['eyes'][k] for k in
                                             ('ipd_px', 'ipd_model', 'eye_center_model', 'eye_radius_px')}))
    else:
        (OUT / 'eye_anchors.json').write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding='utf-8')
        print('TRIPO_EYES_FAIL candidates', json.dumps(cands[:6]))


if __name__ == '__main__':
    main()
