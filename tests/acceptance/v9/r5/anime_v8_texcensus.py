"""R5-03 v8 texture census: HSV distribution, gold pixels fraction + spatial clustering."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v8'
TEX = OUT / 'tex' / 'Color_fa45f324-3901-4e95-8fa1-f0bea511e3c7.png'


def rgb_to_hsv(a):
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mx = a.max(-1); mn = a.min(-1)
    df = mx - mn
    h = np.zeros_like(mx)
    m = df > 1e-6
    rc = np.where(m, (mx - r) / np.where(df == 0, 1, df), 0)
    gc = np.where(m, (mx - g) / np.where(df == 0, 1, df), 0)
    bc = np.where(m, (mx - b) / np.where(df == 0, 1, df), 0)
    h = np.where(mx == r, bc - gc, np.where(mx == g, 2.0 + rc - bc, 4.0 + gc - rc))
    h = (h / 6.0) % 1.0 * 360.0
    s = np.where(mx > 1e-6, df / np.where(mx == 0, 1, mx), 0)
    return h, s, mx


def cc(mask):
    """connected components on a boolean mask (4-neighbour), returns (n, labels)"""
    from collections import deque
    h, w = mask.shape
    lab = np.zeros((h, w), np.int32)
    n = 0
    for i in range(h):
        row = mask[i]
        for j in np.nonzero(row & (lab[i] == 0))[0]:
            if lab[i, j]:
                continue
            n += 1
            dq = deque([(i, j)])
            lab[i, j] = n
            while dq:
                y, x = dq.popleft()
                for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < h and 0 <= xx < w and mask[yy, xx] and lab[yy, xx] == 0:
                        lab[yy, xx] = n
                        dq.append((yy, xx))
    return n, lab


def main():
    im = Image.open(TEX).convert('RGB')
    a = np.asarray(im, dtype=np.float32) / 255.0
    hh, ww = a.shape[:2]
    h, s, v = rgb_to_hsv(a)
    sat_px = (s > 0.25) & (v > 0.15)
    print('texture', ww, hh, 'mean rgb', a.reshape(-1, 3).mean(0).round(3))

    # hue histogram on saturated pixels
    hist, edges = np.histogram(h[sat_px], bins=36, range=(0, 360))
    top = np.argsort(hist)[::-1][:8]
    print('hue top:', [(int(edges[i]), int(hist[i])) for i in top])

    # gold rule (same as earlier rounds): hue 35-62, sat>0.45, val>0.35
    gold = (h >= 35) & (h <= 62) & (s > 0.45) & (v > 0.35)
    n_gold = int(gold.sum())
    frac = n_gold / gold.size
    print('gold px', n_gold, 'frac %.4f%%' % (frac * 100))

    # spatial clustering on a downscaled mask (512)
    small = Image.fromarray((gold * 255).astype(np.uint8)).resize((512, 512), Image.BOX)
    m = np.asarray(small) > 40
    n, lab = cc(m)
    sizes = np.bincount(lab.ravel())[1:]
    order = np.argsort(sizes)[::-1][:8]
    clusters = []
    for k in order:
        ys, xs = np.nonzero(lab == k + 1)
        clusters.append({'px512': int(sizes[k]), 'bbox': [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())],
                         'frac_of_gold': round(float(sizes[k] / max(1, m.sum())), 3)})
    print('gold clusters (512 grid):', n, 'top', clusters[:4])

    out = {'texture': str(TEX.relative_to(ROOT)), 'size': [ww, hh],
           'mean_rgb': [round(float(x), 4) for x in a.reshape(-1, 3).mean(0)],
           'sat_pixel_frac': round(float(sat_px.mean()), 4),
           'hue_hist_36': [int(x) for x in hist],
           'gold_rule': 'hue 35-62, sat>0.45, val>0.35',
           'gold_px': n_gold, 'gold_frac': frac, 'gold_frac_pct': round(frac * 100, 4),
           'gold_clusters_512': n, 'gold_top_clusters': clusters,
           'gold_is_clustered': bool(n <= 40 and clusters and clusters[0]['frac_of_gold'] > 0.5)}
    (OUT / 'texcensus.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    print('TEXCENSUS_OK')


if __name__ == '__main__':
    main()
