"""R5-03 anime NPR: palette comparison against the user's front plate (k-means k=6)."""
import sys
sys.dont_write_bytecode = True

import colorsys
import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v1'
REF = ROOT / 'docs' / 'internal' / 'blender-agent' / 'v9-input' / '新建文件夹 (2)' / '41f2028a-f8a2-4059-a2d9-805aab28ecb5.webp'
K = 6


def load_pixels(path, drop_bg=True):
    im = Image.open(path).convert('RGB')
    a = np.asarray(im, dtype=np.float32) / 255.0
    h, w, _ = a.shape
    flat = a.reshape(-1, 3)
    if drop_bg:
        # background = the corner colours (flat light grey/white)
        corners = np.stack([a[0, 0], a[0, -1], a[-1, 0], a[-1, -1]])
        bg = np.median(corners, axis=0)
        keep = np.abs(flat - bg).max(axis=1) > 0.06
        flat = flat[keep]
    return flat


def kmeans(px, k=K, iters=25, seed=0):
    rng = np.random.default_rng(seed)
    idx = rng.choice(len(px), size=min(len(px), 60000), replace=False)
    sample = px[idx]
    centers = sample[rng.choice(len(sample), size=k, replace=False)]
    for _ in range(iters):
        d = ((sample[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
        lab = d.argmin(axis=1)
        for j in range(k):
            m = lab == j
            if m.any():
                centers[j] = sample[m].mean(axis=0)
    d = ((sample[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
    lab = d.argmin(axis=1)
    counts = np.bincount(lab, minlength=k)
    order = np.argsort(counts)[::-1]
    return [(centers[j], counts[j] / len(sample)) for j in order]


def hue(rgb):
    h, s, v = colorsys.rgb_to_hsv(*[float(min(max(c, 0), 1)) for c in rgb])
    return h * 360.0, s, v


def main():
    ref_px = load_pixels(REF)
    ren_px = load_pixels(OUT / 'npr_outline_front.png')
    ref_c = kmeans(ref_px)
    ren_c = kmeans(ren_px)
    pairs = []
    for rc, rw in ren_c:
        best = None
        for fc, fw in ref_c:
            d = float(np.linalg.norm(rc - fc)) * 255.0
            if best is None or d < best[0]:
                h1, s1, v1 = hue(rc)
                h2, s2, v2 = hue(fc)
                dh = abs(h1 - h2)
                dh = min(dh, 360 - dh)
                best = (d, [round(float(c), 4) for c in fc], round(dh, 2))
        pairs.append({'render_rgb': [round(float(c), 4) for c in rc],
                      'render_weight': round(float(rw), 4),
                      'nearest_ref_rgb': best[1], 'distance_rgb': round(best[0], 2),
                      'hue_diff_deg': best[2]})
    mean_d = float(np.mean([p['distance_rgb'] for p in pairs]))
    mean_h = float(np.mean([p['hue_diff_deg'] for p in pairs]))
    out = {'reference': str(REF.relative_to(ROOT)), 'k': K,
           'ref_palette': [{'rgb': [round(float(c), 4) for c in c], 'weight': round(float(w), 4)}
                           for c, w in ref_c],
           'render_palette': [{'rgb': [round(float(c), 4) for c in c], 'weight': round(float(w), 4)}
                              for c, w in ren_c],
           'pairs': pairs, 'meanNearestDistanceRGB': round(mean_d, 2), 'meanHueDiffDeg': round(mean_h, 2)}
    (OUT / 'palette.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    print('PALETTE_OK meanNearestDistanceRGB %.2f  meanHueDiff %.2f deg' % (mean_d, mean_h))
    for p in pairs:
        print('  render %s  -> ref %s  d=%.1f  dh=%.1f' % (p['render_rgb'], p['nearest_ref_rgb'],
                                                           p['distance_rgb'], p['hue_diff_deg']))


if __name__ == '__main__':
    main()
