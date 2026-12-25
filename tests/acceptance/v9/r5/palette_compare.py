"""R5-03: compare dominant colour palette of the anime reference crop vs stylized render.

k-means (k=6) on masked pixels, RGB centres with weights; report nearest-centre
distance per candidate colour and hue difference. Also records that outlined
line-art is not implemented, so '线稿' cannot be compared.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
REF = ROOT / 'docs/internal/blender-agent/v9-input/crops/character_front.png'
CAND = ROOT / 'tests/acceptance/runs/v9-r5-anime-stylized-v1/stylized_front.png'
OUT = ROOT / 'tests/acceptance/evidence/v9/r5-materials/anime-stylized-palette.json'


def kmeans(pixels, k=6, iters=30, seed=0):
    rng = np.random.default_rng(seed)
    idx = rng.choice(len(pixels), k, replace=False)
    cent = pixels[idx].astype(np.float64)
    for _ in range(iters):
        d = ((pixels[:, None, :] - cent[None, :, :]) ** 2).sum(axis=2)
        lab = d.argmin(axis=1)
        for j in range(k):
            m = lab == j
            if m.any():
                cent[j] = pixels[m].mean(axis=0)
    d = ((pixels[:, None, :] - cent[None, :, :]) ** 2).sum(axis=2)
    lab = d.argmin(axis=1)
    w = np.array([(lab == j).mean() for j in range(k)])
    order = np.argsort(-w)
    return cent[order], w[order]


def hue_of(rgb):
    r, g, b = np.asarray(rgb, float) / 255.0
    mx, mn = max(r, g, b), min(r, g, b)
    df = mx - mn
    if df < 1e-6:
        return None
    if mx == r:
        h = ((g - b) / df) % 6
    elif mx == g:
        h = (b - r) / df + 2
    else:
        h = (r - g) / df + 4
    return round(float(h * 60.0), 1)


def main():
    cand_path = Path(sys.argv[1]) if len(sys.argv) > 1 else CAND
    out_path = Path(sys.argv[2]) if len(sys.argv) > 2 else OUT
    ref = np.array(Image.open(REF).convert('RGB')).astype(np.float64)
    bg = ref[0, 0]
    d = np.sqrt(((ref - bg) ** 2).sum(axis=2))
    ref_px = ref[d > 35]
    im = Image.open(cand_path).convert('RGBA')
    arr = np.array(im).astype(np.float64)
    cand_px = arr[arr[..., 3] > 128][:, :3]

    rng = np.random.default_rng(0)
    if len(ref_px) > 40000:
        ref_px = ref_px[rng.choice(len(ref_px), 40000, replace=False)]
    if len(cand_px) > 40000:
        cand_px = cand_px[rng.choice(len(cand_px), 40000, replace=False)]

    rc, rw = kmeans(ref_px, 6)
    cc, cw = kmeans(cand_px, 6)

    def rows(c, w):
        out = []
        for i in range(len(c)):
            out.append({'rgb': [int(round(x)) for x in c[i]], 'weight': round(float(w[i]), 3),
                        'hueDeg': hue_of(c[i])})
        return out

    # nearest reference centre for each candidate centre (RGB Euclidean distance)
    matches = []
    for i in range(len(cc)):
        dists = np.sqrt(((rc - cc[i]) ** 2).sum(axis=1))
        j = int(dists.argmin())
        matches.append({'candIndex': i, 'refIndex': j, 'distance': round(float(dists[j]), 1)})
    mean_dist = round(float(np.mean([m['distance'] for m in matches])), 1)

    def dominant_hue(c, w):
        num = den = 0.0
        for ci, wi in zip(c, w):
            h = hue_of(ci)
            if h is None:
                continue
            a = np.radians(h)
            num += wi * np.sin(a)
            den += wi * np.cos(a)
        return round(float(np.degrees(np.arctan2(num, den)) % 360), 1)

    hr, hc = dominant_hue(rc, rw), dominant_hue(cc, cw)
    dh = abs(hr - hc)
    dh = min(dh, 360 - dh)

    out = {
        'schema': 'v9_r5_anime_palette_compare.v1',
        'reference': str(REF.relative_to(ROOT)),
        'candidate': str(cand_path.relative_to(ROOT)) if cand_path.is_relative_to(ROOT) else str(cand_path),
        'method': 'k-means k=6 on masked pixels (ref: distance>35 from corner bg; cand: alpha>128), RGB centre + weight',
        'referencePalette': rows(rc, rw),
        'candidatePalette': rows(cc, cw),
        'nearestRefDistanceRGB': matches,
        'meanNearestDistanceRGB': mean_dist,
        'dominantHueRefDeg': hr,
        'dominantHueCandDeg': hc,
        'dominantHueDiffDeg': round(dh, 1),
        'lineArtComparison': 'NOT DONE: no outline/line-art pass was implemented (toon ramp is fill-only); color-block palette compared only',
        'limits': [
            '线稿：未实现描边 pass，无法与参考线稿对照（如实记未验证）。',
            '对照是 k-means 主色板 RGB/色相距离，不是逐区域色块或像素级比较。',
        ],
    }
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    print('PALETTE_OK', 'meanDist', mean_dist, 'hue', hr, hc, 'diff', round(dh, 1))


if __name__ == '__main__':
    main()
