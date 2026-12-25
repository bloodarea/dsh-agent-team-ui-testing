"""R5-03 v2: palette comparison (overall k=6) + per-zone nearest-colour distance."""
import sys
sys.dont_write_bytecode = True

import colorsys
import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v7'
REF = ROOT / 'docs/internal/blender-agent/v9-input' / '\u65b0\u5efa\u6587\u4ef6\u5939 (2)' / \
      '41f2028a-f8a2-4059-a2d9-805aab28ecb5.webp'
K = 6


def load_px(path, drop_bg=True):
    a = np.asarray(Image.open(path).convert('RGB'), dtype=np.float32) / 255.0
    flat = a.reshape(-1, 3)
    if drop_bg:
        bg = np.median(np.stack([a[0, 0], a[0, -1], a[-1, 0], a[-1, -1]]), axis=0)
        flat = flat[np.abs(flat - bg).max(axis=1) > 0.06]
    return flat


def kmeans(px, k=K, iters=25, seed=0):
    rng = np.random.default_rng(seed)
    idx = rng.choice(len(px), size=min(len(px), 60000), replace=False)
    s = px[idx]
    c = s[rng.choice(len(s), size=k, replace=False)]
    for _ in range(iters):
        lab = ((s[:, None, :] - c[None, :, :]) ** 2).sum(2).argmin(1)
        for j in range(k):
            m = lab == j
            if m.any():
                c[j] = s[m].mean(0)
    lab = ((s[:, None, :] - c[None, :, :]) ** 2).sum(2).argmin(1)
    cnt = np.bincount(lab, minlength=k)
    order = np.argsort(cnt)[::-1]
    return [(c[j], cnt[j] / len(s)) for j in order]


def hsv(rgb):
    h, s, v = colorsys.rgb_to_hsv(*[float(min(max(x, 0), 1)) for x in rgb])
    return h * 360.0, s, v


def hue_delta(a, b):
    h1, _, _ = hsv(a)
    h2, _, _ = hsv(b)
    d = abs(h1 - h2)
    return min(d, 360 - d)


def main():
    ref_c = kmeans(load_px(REF))
    ren_c = kmeans(load_px(OUT / 'npr_outline_front.png'))
    pairs = []
    for rc, rw in ren_c:
        d, best = min(((float(np.linalg.norm(rc - fc)) * 255.0, fc) for fc, _ in ref_c), key=lambda t: t[0])
        pairs.append({'render_rgb': [round(float(v), 4) for v in rc], 'weight': round(float(rw), 4),
                      'nearest_ref_rgb': [round(float(v), 4) for v in best],
                      'distance_rgb': round(d, 2), 'hue_diff_deg': round(hue_delta(rc, best), 2)})
    mean_d = float(np.mean([p['distance_rgb'] for p in pairs]))
    mean_h = float(np.mean([p['hue_diff_deg'] for p in pairs]))

    b = json.loads((OUT / 'anime_npr_v7_build.json').read_text(encoding='utf-8'))
    per_zone = {}
    for z, base in b['base_colours'].items():
        d, best = min(((float(np.linalg.norm(np.array(base) - fc)) * 255.0, fc) for fc, _ in ref_c), key=lambda t: t[0])
        per_zone[z] = {'zone_base_rgb': [round(float(v), 4) for v in base],
                       'nearest_ref_rgb': [round(float(v), 4) for v in best],
                       'distance_rgb': round(d, 2),
                       'hue_diff_deg': round(hue_delta(base, best), 2),
                       'faces': b['stats'][z]['faces']}

    out = {'reference': str(REF.relative_to(ROOT)), 'k': K,
           'ref_palette': [{'rgb': [round(float(v), 4) for v in c], 'weight': round(float(w), 4)} for c, w in ref_c],
           'render_palette': [{'rgb': [round(float(v), 4) for v in c], 'weight': round(float(w), 4)} for c, w in ren_c],
           'pairs': pairs, 'meanNearestDistanceRGB': round(mean_d, 2),
           'meanHueDiffDeg': round(mean_h, 2), 'per_zone': per_zone}
    (OUT / 'palette.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    print('PALETTE_V2_OK mean_d=%.2f mean_hue=%.2f' % (mean_d, mean_h))
    for z, v in per_zone.items():
        print('  %-7s base %s -> ref %s  d=%.1f dh=%.1f' % (z, v['zone_base_rgb'], v['nearest_ref_rgb'],
                                                            v['distance_rgb'], v['hue_diff_deg']))


if __name__ == '__main__':
    main()




