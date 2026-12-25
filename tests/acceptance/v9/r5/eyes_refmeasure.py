"""R5 eyes experiment - reference eye measurement (2D, no generation).

Measures eye anchors on the user plates:
  realistic (dc05): the two dark glasses rims -> lens centres + lens radius
                    (the lens centre is the eye centre; IPD comes straight out of it)
  anime     (41f2): the two saturated amber irises -> iris centres + iris radius

Output: runs/v9-r5-eyes-v1/refmeasure.json  (px + normalised-to-head-bbox coords)

Run with the gen3d conda python (cv2 available there):
  F:\\conda-envs\\gen3d\\Scripts\\python.exe -B eyes_refmeasure.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
RUN = ROOT / 'tests/acceptance/runs/v9-r5-head-gen-v2'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-eyes-v1'


def head_mask(bgr):
    rgb = bgr[..., ::-1].astype(np.int16)
    corners = np.stack([rgb[0, 0], rgb[0, -1], rgb[-1, 0], rgb[-1, -1]])
    bg = np.median(corners, axis=0)
    m = (np.abs(rgb - bg[None, None, :]).max(axis=2) > 12).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    if n > 1:
        keep = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        m = (lab == keep).astype(np.uint8)
    return m


def blobs(mask, min_area, max_area):
    n, lab, stats, cent = cv2.connectedComponentsWithStats(mask, 8)
    out = []
    for i in range(1, n):
        a = int(stats[i, cv2.CC_STAT_AREA])
        if not (min_area <= a <= max_area):
            continue
        x, y, w, h = (int(stats[i, cv2.CC_STAT_LEFT]), int(stats[i, cv2.CC_STAT_TOP]),
                      int(stats[i, cv2.CC_STAT_WIDTH]), int(stats[i, cv2.CC_STAT_HEIGHT]))
        out.append({'cx': float(cent[i][0]), 'cy': float(cent[i][1]), 'area': a,
                    'w': w, 'h': h, 'bbox': [x, y, w, h]})
    out.sort(key=lambda r: r['area'], reverse=True)
    return out


def pick_pair(blobs, cx):
    """two blobs on opposite sides of the head centre, similar size and height."""
    best = None
    for i in range(len(blobs)):
        for j in range(i + 1, len(blobs)):
            a, b = blobs[i], blobs[j]
            if (a['cx'] - cx) * (b['cx'] - cx) >= 0:
                continue
            ra = max(a['w'], a['h']) / 2
            rb = max(b['w'], b['h']) / 2
            if min(ra, rb) / max(ra, rb) < 0.65:
                continue
            dy = abs(a['cy'] - b['cy'])
            if dy > 0.6 * max(ra, rb):
                continue
            score = ra * rb / (1 + dy)
            if best is None or score > best[0]:
                best = (score, a, b)
    return None if best is None else (best[1], best[2])


def measure(style):
    plate = RUN / style / 'refs' / 'front.png'
    bgr = cv2.imread(str(plate), cv2.IMREAD_COLOR)
    h, w = bgr.shape[:2]
    hm = head_mask(bgr)
    ys, xs = np.nonzero(hm)
    hb = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
    hcx = (hb[0] + hb[2]) / 2

    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    reg = np.zeros_like(hm)
    reg[int(hb[1] + 0.22 * (hb[3] - hb[1])):int(hb[1] + 0.62 * (hb[3] - hb[1])),
        int(hb[0] + 0.15 * (hb[2] - hb[0])):int(hb[0] + 0.85 * (hb[2] - hb[0]))] = 1

    if style == 'realistic':
        # dark glasses rim: find the row band with the most "very dark" pixels in the
        # upper face, then split that band into left / right rim clusters.
        v = hsv[..., 2].astype(np.int16)
        dark = ((v < 110) & (reg > 0)).astype(np.uint8)
        rows = dark.sum(axis=1).astype(float)
        k = np.ones(31) / 31
        sm = np.convolve(rows, k, mode='same')
        y0 = int(np.argmax(sm))
        band = slice(max(0, y0 - 70), min(h, y0 + 70))
        prof = dark[band].sum(axis=0).astype(float)
        cols = np.convolve(prof, np.ones(9) / 9, mode='same')
        on = cols > (cols.max() * 0.25)
        runs, start = [], None
        for i, f in enumerate(on):
            if f and start is None:
                start = i
            elif not f and start is not None:
                if i - start > 25:
                    runs.append((start, i))
                start = None
        if start is not None:
            runs.append((start, len(on)))
        # group runs into left / right of the head centre
        left = [r for r in runs if (r[0] + r[1]) / 2 < hcx]
        right = [r for r in runs if (r[0] + r[1]) / 2 >= hcx]
        res = {'style': style, 'plate': str(plate.relative_to(ROOT)), 'plate_size': [w, h],
               'head_bbox': hb, 'method': 'dark rim row-band + column runs', 'blob_count': len(runs),
               'top_blobs': [{'run': r, 'cx': (r[0] + r[1]) / 2} for r in runs[:8]],
               'rim_band_y': y0}
        if left and right:
            lx0 = min(r[0] for r in left)
            lx1 = max(r[1] for r in left)
            rx0 = min(r[0] for r in right)
            rx1 = max(r[1] for r in right)
            a = {'cx': (lx0 + lx1) / 2, 'cy': float(y0), 'w': lx1 - lx0, 'h': 0}
            b = {'cx': (rx0 + rx1) / 2, 'cy': float(y0), 'w': rx1 - rx0, 'h': 0}
            ipd = abs(a['cx'] - b['cx'])
            r_lens = (a['w'] + b['w']) / 4
            res['eyes_px'] = {'left_in_image': [round(a['cx'], 2), round(a['cy'], 2)],
                              'right_in_image': [round(b['cx'], 2), round(b['cy'], 2)],
                              'ipd_px': round(float(ipd), 2),
                              'iris_radius_px': round(float(r_lens), 2),
                              'eye_centre_y_px': round(float(a['cy']), 2)}
            res['normalised'] = {
                'ipd_over_head_width': round(float(ipd / (hb[2] - hb[0])), 4),
                'iris_radius_over_head_width': round(float(r_lens / (hb[2] - hb[0])), 4),
                'eye_line_v_over_head_height': round(float((a['cy'] - hb[1]) / (hb[3] - hb[1])), 4),
                'eye_centre_u_offset': round(float(((a['cx'] + b['cx']) / 2 - hcx) / (hb[2] - hb[0])), 4),
                'lens_radius_over_ipd': round(float(r_lens / max(1.0, ipd)), 4),
            }
            vis = bgr.copy()
            for cx_, cy_ in ((a['cx'], a['cy']), (b['cx'], b['cy'])):
                cv2.circle(vis, (int(cx_), int(cy_)), int(r_lens), (0, 0, 255), 6)
                cv2.drawMarker(vis, (int(cx_), int(cy_)), (0, 255, 0), cv2.MARKER_CROSS, 60, 5)
            cv2.imwrite(str(OUT / style / 'ref_eye_detect.png'),
                        cv2.resize(vis[max(0, hb[1]):min(h, hb[1] + int(0.75 * (hb[3] - hb[1]))),
                                       max(0, hb[0]):min(w, hb[2])], None, fx=0.55, fy=0.55))
        return res
    else:
        s = hsv[..., 1].astype(np.int16)
        v = hsv[..., 2].astype(np.int16)
        # amber iris: saturated, mid-to-high value, hue ~10-30 (OpenCV H 0..179)
        hh = hsv[..., 0].astype(np.int16)
        cand = ((s > 120) & (v > 90) & (hh > 5) & (hh < 35) & (reg > 0)).astype(np.uint8)
        mode = 'saturated amber iris'
        min_a, max_a = 300, 60000

    cand = cv2.morphologyEx(cand, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    bl = blobs(cand, min_a, max_a)
    pair = pick_pair(bl, hcx)
    res = {'style': style, 'plate': str(plate.relative_to(ROOT)), 'plate_size': [w, h],
           'head_bbox': hb, 'method': mode, 'blob_count': len(bl),
           'top_blobs': [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in b.items()}
                         for b in bl[:6]]}
    if pair:
        a, b = pair
        ipd = abs(a['cx'] - b['cx'])
        res['eyes_px'] = {'left_in_image': [round(a['cx'], 2), round(a['cy'], 2)],
                          'right_in_image': [round(b['cx'], 2), round(b['cy'], 2)],
                          'ipd_px': round(float(ipd), 2),
                          'iris_radius_px': round(float((max(a['w'], a['h']) + max(b['w'], b['h'])) / 4), 2),
                          'eye_centre_y_px': round(float((a['cy'] + b['cy']) / 2), 2)}
        # normalised to the head bbox (u across, v down) -> used to place geometry on the model
        res['normalised'] = {
            'ipd_over_head_width': round(float(ipd / (hb[2] - hb[0])), 4),
            'iris_radius_over_head_width': round(float(res['eyes_px']['iris_radius_px'] / (hb[2] - hb[0])), 4),
            'eye_line_v_over_head_height': round(float((res['eyes_px']['eye_centre_y_px'] - hb[1]) / (hb[3] - hb[1])), 4),
            'eye_centre_u_offset': round(float(((a['cx'] + b['cx']) / 2 - hcx) / (hb[2] - hb[0])), 4),
        }
        # visual check strip: eyes boxed on the plate
        vis = bgr.copy()
        for e in (a, b):
            cv2.circle(vis, (int(e['cx']), int(e['cy'])), int(max(e['w'], e['h']) / 2), (0, 0, 255), 6)
            cv2.drawMarker(vis, (int(e['cx']), int(e['cy'])), (0, 255, 0), cv2.MARKER_CROSS, 60, 5)
        cv2.imwrite(str(OUT / style / 'ref_eye_detect.png'),
                    cv2.resize(vis[max(0, hb[1]):min(h, hb[1] + int(0.75 * (hb[3] - hb[1]))),
                                   max(0, hb[0]):min(w, hb[2])], None, fx=0.55, fy=0.55))
    else:
        res['eyes_px'] = None
    return res


def main():
    out = {}
    for style in ('realistic', 'anime'):
        (OUT / style).mkdir(parents=True, exist_ok=True)
        out[style] = measure(style)
        print('REF_EYES', style, json.dumps({k: out[style][k] for k in ('method', 'eyes_px', 'normalised')}
                                            if out[style].get('eyes_px') else {'style': style, 'eyes_px': None},
                                            ensure_ascii=False))
    (OUT / 'refmeasure.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
