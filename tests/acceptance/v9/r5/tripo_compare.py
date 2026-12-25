"""R5 target inspection - reference vs Tripo comparison sheets."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-tripo-inspect-v1'
REF = ROOT / 'docs/internal/blender-agent/v9-input' / '\u65b0\u5efa\u6587\u4ef6\u5939'
FONT = 'C:/Windows/Fonts/arial.ttf'

REFS = {
    'front': REF / 'dc05a842-6f07-4251-a88e-e794200e6d9b.webp',
    'oblique': REF / '9a373a9b-107e-4113-a169-d5170af1f8ca.webp',
    'side': REF / 'b94cd220-68a1-46ac-94c3-a8c4f18c3a6b.webp',
    'back': REF / '3ce54086-85af-4702-af49-6c24aca6e61d.webp',
}
ROW_LABEL = ['user reference', 'tripo (textured)', 'tripo (clay)']
CELL, TOP, TARGET = 460, 70, 390


def mask_of(im):
    a = np.asarray(im.convert('RGBA'), dtype=np.uint8)
    if a[..., 3].min() < 250:
        return a[..., 3] > 20
    rgb = a[..., :3].astype(np.int16)
    bg = np.median(np.stack([rgb[0, 0], rgb[0, -1], rgb[-1, 0], rgb[-1, -1]]), axis=0)
    return np.abs(rgb - bg[None, None, :]).max(axis=2) > 12


def draw_cell(sheet, d, im, label, x0, y0):
    m = mask_of(im)
    ys, xs = np.nonzero(m)
    bb = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    rgba = im.convert('RGBA')
    flat = Image.new('RGB', rgba.size, (255, 255, 255))
    flat.paste(rgba, mask=rgba.split()[3])
    c = flat.crop(bb)
    sc = TARGET / c.width
    c = c.resize((TARGET, max(1, round(c.height * sc))), Image.LANCZOS)
    canvas = Image.new('RGB', (CELL, CELL), (255, 255, 255))
    canvas.paste(c, ((CELL - c.width) // 2, TOP))
    sheet.paste(canvas, (x0, y0))
    d.rectangle([x0, y0, x0 + CELL - 1, y0 + CELL - 1], outline=(228, 228, 228), width=2)
    d.text((x0 + 10, y0 + 8), label, fill=(25, 25, 25), font=ImageFont.truetype(FONT, 17))


def main():
    cols = [('front', 'tex_front.png', 'clay_front.png'),
            ('oblique 25 (nose->right)', 'tex_m25.png', 'clay_m25.png'),
            ('side 90 (nose->right)', 'tex_side.png', 'clay_side.png'),
            ('back', 'tex_back.png', 'clay_back.png')]
    sheet = Image.new('RGB', (CELL * 4, CELL * 3 + 46), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    d.text((10, 8), 'Tripo head vs user reference (same rig: 3-point area lights, ortho, AgX; '
                    'each cell normalised by content width, top aligned)',
           fill=(10, 10, 10), font=ImageFont.truetype(FONT, 19))
    for r, lab in enumerate(ROW_LABEL):
        for c, (cl, tex, clay) in enumerate(cols):
            if r == 0:
                p, t = REFS[cl.split(' ')[0]], lab + ': ' + cl
            elif r == 1:
                p, t = OUT / tex, lab + ': ' + cl
            else:
                p, t = OUT / clay, lab + ': ' + cl
            if p.exists():
                draw_cell(sheet, d, Image.open(p), t, c * CELL, 40 + r * CELL)
            else:
                d.text((c * CELL + 10, 40 + r * CELL + 80), 'MISSING ' + p.name, fill=(200, 0, 0),
                       font=ImageFont.truetype(FONT, 15))
    sheet.save(OUT / 'compare_views.png', 'PNG')

    a = Image.open(REFS['front'])
    b = Image.open(OUT / 'tex_face_closeup.png')
    sheet2 = Image.new('RGB', (CELL * 2, CELL + 40), (255, 255, 255))
    d2 = ImageDraw.Draw(sheet2)
    d2.text((10, 8), 'face closeup: user reference vs tripo textured '
                     '(tripo framed by eye centre + IPD, crown excluded)',
            fill=(10, 10, 10), font=ImageFont.truetype(FONT, 18))
    draw_cell(sheet2, d2, a, 'user reference front', 0, 40)
    draw_cell(sheet2, d2, b, 'tripo face closeup (1.9xIPD)', CELL, 40)
    sheet2.save(OUT / 'compare_face.png', 'PNG')

    (OUT / 'compare.json').write_text(json.dumps(
        {'compare_views': 'compare_views.png', 'compare_face': 'compare_face.png',
         'refs': {k: str(v.relative_to(ROOT)) for k, v in REFS.items()}}, ensure_ascii=False, indent=2),
        encoding='utf-8')
    print('TRIPO_COMPARE_OK compare_views.png compare_face.png')


if __name__ == '__main__':
    main()
