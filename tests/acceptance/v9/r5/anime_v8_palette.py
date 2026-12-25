"""R5-03 v8 palette check: k=6 palettes of the reference face closeups vs the v8 NPR renders."""
import sys
sys.dont_write_bytecode = True

import colorsys
import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v8'
V9IN = ROOT / 'docs/internal/blender-agent/v9-input' / '\u65b0\u5efa\u6587\u4ef6\u5939 (2)'
REFS = ['fce7cc45-9722-4e94-b388-ba7b704b04e4.webp', '81836bdc-96eb-44f8-b074-05d6da437d72.webp']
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
    d = abs(hsv(a)[0] - hsv(b)[0])
    return min(d, 360 - d)


def compare(ren_px, ref_c):
    ren_c = kmeans(ren_px)
    pairs = []
    for rc, rw in ren_c:
        d, best = min(((float(np.linalg.norm(rc - fc)) * 255.0, fc) for fc, _ in ref_c),
                      key=lambda t: t[0])
        pairs.append({'render_rgb': [round(float(v), 4) for v in rc], 'weight': round(float(rw), 4),
                      'nearest_ref_rgb': [round(float(v), 4) for v in best],
                      'distance_rgb': round(d, 2), 'hue_diff_deg': round(hue_delta(rc, best), 2)})
    return ren_c, pairs, round(float(np.mean([p['distance_rgb'] for p in pairs])), 2), \
        round(float(np.mean([p['hue_diff_deg'] for p in pairs])), 2)


def main():
    out = {'k': K, 'refs': {}, 'renders': {}}
    ref_pals = {}
    for r in REFS:
        px = load_px(V9IN / r)
        ref_pals[r] = kmeans(px)
        out['refs'][r] = {'palette': [{'rgb': [round(float(v), 4) for v in c], 'weight': round(float(w), 4)}
                                      for c, w in ref_pals[r]],
                          'pixels': int(len(px))}
    for tag in ('npr_outline_face.png', 'npr_outline_front.png', 'npr_nooutline_face.png',
                'npr_nooutline_front.png'):
        px = load_px(OUT / tag)
        entry = {}
        for r in REFS:
            ren_c, pairs, md, mh = compare(px, ref_pals[r])
            entry[r] = {'meanNearestDistanceRGB': md, 'meanHueDiffDeg': mh, 'pairs': pairs,
                        'render_palette': [{'rgb': [round(float(v), 4) for v in c],
                                            'weight': round(float(w), 4)} for c, w in ren_c]}
        out['renders'][tag] = entry

    # per-zone check against the union of both references
    union = ref_pals[REFS[0]] + ref_pals[REFS[1]]
    b = json.loads((OUT / 'anime_npr_v8_build.json').read_text(encoding='utf-8'))
    pz = {}
    for z, base in b['base_colours'].items():
        d, best = min(((float(np.linalg.norm(np.array(base) - fc)) * 255.0, fc) for fc, _ in union),
                      key=lambda t: t[0])
        pz[z] = {'zone_base_rgb': [round(float(v), 4) for v in base],
                 'nearest_ref_rgb': [round(float(v), 4) for v in best],
                 'distance_rgb': round(d, 2), 'hue_diff_deg': round(hue_delta(base, best), 2),
                 'faces': b['stats'][z]['faces']}
    out['per_zone'] = pz
    (OUT / 'palette.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    for it in ('npr_outline_face.png', 'npr_outline_front.png'):
        for r in REFS:
            e = out['renders'][it][r]
            print('%-24s %s  mean_d=%.2f mean_hue=%.2f' % (it, r[:8], e['meanNearestDistanceRGB'],
                                                           e['meanHueDiffDeg']))
    for z, v in pz.items():
        print('  %-7s base %s -> ref %s d=%.1f' % (z, v['zone_base_rgb'], v['nearest_ref_rgb'], v['distance_rgb']))


if __name__ == '__main__':
    main()
