"""R3 full-body silhouette proportions and landmark rows (reference vs render)."""
import json
from pathlib import Path
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/evidence/v9/bodies/r3'


def fg_ref(rgb):
    corners = np.concatenate([rgb[:8, :8].reshape(-1, 3), rgb[:8, -8:].reshape(-1, 3),
                              rgb[-8:, :8].reshape(-1, 3), rgb[-8:, -8:].reshape(-1, 3)])
    bg = np.median(corners, axis=0)
    b = (np.abs(rgb.astype(float) - bg).max(axis=2) > 14).astype(np.uint8) * 255
    n, lab, st, _ = cv2.connectedComponentsWithStats(b)
    return (lab == 1 + int(np.argmax(st[1:, 4]))).astype(np.uint8) * 255


def load_mask(path):
    im = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if im.shape[2] == 4:
        return im, (im[:, :, 3] > 16).astype(np.uint8) * 255
    return im, fg_ref(im[:, :, :3])


def measure(mask):
    ys, xs = np.where(mask > 0)
    y0, y1 = int(ys.min()), int(ys.max()); x0, x1 = int(xs.min()), int(xs.max())
    h = y1 - y0 + 1
    widths = []
    for y in range(y0, y1 + 1):
        xx = np.where(mask[y] > 0)[0]
        widths.append(int(xx.max() - xx.min() + 1) if len(xx) else 0)
    W = np.array(widths, float) / h
    head_w = W[:int(h * 0.14)].max()
    shoulder_i = int(h * 0.15) + int(np.argmax(W[int(h * 0.15):int(h * 0.35)]))
    hip_i = int(h * 0.35) + int(np.argmax(W[int(h * 0.35):int(h * 0.60)]))
    shoulder_w = W[shoulder_i]; hip_w = W[hip_i]
    knee_i = int(h * 0.60) + int(np.argmin(W[int(h * 0.60):int(h * 0.82)]))
    ankle_i = int(h * 0.82) + int(np.argmin(W[int(h * 0.82):int(h * 0.97)]))
    hem_w = W[int(h * 0.78):].max()
    return {'heightPx': h, 'bbox': [x0, y0, x1, y1],
            'headWidthOverHeight': round(float(head_w), 4),
            'shoulderWidthOverHeight': round(float(shoulder_w), 4),
            'hipWidthOverHeight': round(float(hip_w), 4),
            'hemWidthOverHeight': round(float(hem_w), 4),
            'shoulderYFraction': round((shoulder_i + 1) / h, 4),
            'hipYFraction': round((hip_i + 1) / h, 4),
            'kneeYFraction': round((knee_i + 1) / h, 4),
            'ankleYFraction': round((ankle_i + 1) / h, 4)}


def annotate(path, mask, m, outpath):
    im = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if im.shape[2] == 4:
        bg = np.full((im.shape[0], im.shape[1], 3), 12, np.uint8)
        a = im[:, :, 3:4] / 255.0
        im = (im[:, :, :3] * a + bg * (1 - a)).astype(np.uint8)
    x0, y0, x1, y1 = m['bbox']; h = m['heightPx']
    for key, color in [('shoulderYFraction', (0, 200, 255)), ('hipYFraction', (0, 255, 0)),
                       ('kneeYFraction', (255, 180, 0)), ('ankleYFraction', (255, 0, 255))]:
        y = int(y0 + m[key] * h)
        cv2.line(im, (max(0, x0 - 20), y), (min(im.shape[1] - 1, x1 + 20), y), color, 2)
        cv2.putText(im, key.replace('YFraction', ''), (max(2, x0 - 18), max(20, y - 5)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
    cv2.imwrite(str(outpath), im)


def main():
    pairs = {
        'realistic': (ROOT / 'docs/internal/blender-agent/v9-input/front.png',
                      ROOT / 'tests/acceptance/runs/v9-r3-realistic-body-v2/front.png'),
        'anime': (ROOT / 'docs/internal/blender-agent/v9-input/crops/character_front.png',
                  ROOT / 'tests/acceptance/runs/v9-r3-anime-body-v1/front.png'),
    }
    result = {'schema': 'v9_r3_body_measurements.v1', 'date': '2026-12-15', 'targets': {}}
    for target, (refp, candp) in pairs.items():
        rim, rmask = load_mask(refp)
        cim, cmask = load_mask(candp)
        r = measure(rmask); c = measure(cmask)
        keys = ['headWidthOverHeight', 'shoulderWidthOverHeight', 'hipWidthOverHeight',
                'shoulderYFraction', 'hipYFraction', 'kneeYFraction', 'ankleYFraction']
        errs = {k: round(abs(c[k] - r[k]) / max(1e-9, r[k]) * 100, 2) for k in keys}
        result['targets'][target] = {'reference': r, 'candidate': c,
                                     'relativeErrorPct': errs, 'maxErrorPct': max(errs.values()),
                                     'within5Pct': max(errs.values()) <= 5.0,
                                     'source': {'reference': str(refp.relative_to(ROOT)),
                                                'candidate': str(candp.relative_to(ROOT))}}
        annotate(candp, cmask, c, OUT / f'annotated-{target}.png')
        annotate(refp, rmask, r, OUT / f'annotated-{target}-reference.png')
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'measurements.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: {'maxErrorPct': v['maxErrorPct'], 'within5Pct': v['within5Pct']} for k, v in result['targets'].items()}, indent=2))


if __name__ == '__main__':
    main()
