"""Prepare head/shoulder RGBA reference crops for Hunyuan3D-2mv (R2).

Crops the head-and-shoulder band from the locked reference views, removes the
flat studio background by border-connected flood fill, pads each view to a
square without changing the subject scale, and writes a manifest.
"""
import hashlib
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[4]
REF = ROOT / 'docs/internal/blender-agent/v9-input'
OUT = ROOT / 'tests/acceptance/evidence/v9/heads/r2/inputs'

VIEWS = {
    'realistic': {
        'front': (REF / 'front.png', (0, 0, 379, 360)),
        'side': (REF / 'side.png', (0, 0, 310, 360)),
        'back': (REF / 'back.png', (0, 0, 390, 360)),
    },
    'anime': {
        'front': (REF / 'crops/character_front.png', (85, 0, 625, 600)),
        'side': (REF / 'crops/character_side.png', (0, 0, 580, 600)),
        'back': (REF / 'crops/character_back.png', (0, 0, 732, 600)),
    },
}


def cutout(img):
    """Return RGBA: border-connected near-uniform light background -> transparent."""
    rgb = img.convert('RGB')
    w, h = rgb.size
    px = rgb.load()
    # sample four corners
    samples = [px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]]
    bg = tuple(sorted(s[c] for s in samples)[1] for c in range(3))
    tol = 26
    mask = Image.new('L', (w, h), 0)
    mp = mask.load()
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            if abs(r - bg[0]) + abs(g - bg[1]) + abs(b - bg[2]) <= tol:
                mp[x, y] = 255
    # border-connected flood fill on the background candidate map
    ff = mask.copy()
    for seed in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        if ff.getpixel(seed) == 255:
            ImageDraw.floodfill(ff, seed, 128)
    bgmask = ff.point(lambda v: 255 if v == 128 else 0)
    # Grow the background map by ~4 px to remove the light-gray anti-aliased halo,
    # then soften the matte slightly.
    bgmask = bgmask.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(0.6))
    alpha = bgmask.point(lambda v: 255 - v)
    out = rgb.convert('RGBA')
    out.putalpha(alpha)
    return out


def square_pad(img, size=1024):
    bbox = img.getchannel('A').getbbox() or (0, 0, img.width, img.height)
    img = img.crop(bbox)
    w, h = img.size
    scale = min(size / w, size / h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    img = img.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    canvas.alpha_composite(img, ((size - nw) // 2, (size - nh) // 2))
    return canvas


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {'schema': 'v9_r2_head_inputs.v1', 'source': str(REF.relative_to(ROOT)),
                'views': {}}
    for target, views in VIEWS.items():
        manifest['views'][target] = {}
        for name, (src, box) in views.items():
            im = Image.open(src).convert('RGB').crop(box)
            rgba = square_pad(cutout(im))
            tdir = OUT / target
            tdir.mkdir(parents=True, exist_ok=True)
            dst = tdir / f'{name}.png'
            rgba.save(dst)
            manifest['views'][target][name] = {
                'source': str(src.relative_to(ROOT)), 'cropBox': list(box),
                'file': str(dst.relative_to(OUT)), 'size': list(rgba.size),
                'alphaBBox': list(rgba.getchannel('A').getbbox() or []),
                'sha256': hashlib.sha256(dst.read_bytes()).hexdigest(),
            }
    (OUT / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('wrote', OUT)


if __name__ == '__main__':
    main()
