"""R5 eyes experiment - step 4: four-panel comparison sheet.

  [ 原始参考 | 旧灰模 | 修复灰模 | 眼部着色版 ]  x  [ front, oblique ]

Normalisation: content-bbox width equalised + top aligned (same rule as head-gen-v2 so
the sheets stay comparable).
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[4]
HG = ROOT / 'tests/acceptance/runs/v9-r5-head-gen-v2'
EY = ROOT / 'tests/acceptance/runs/v9-r5-eyes-v1'
CELL, TOP, TARGET = 470, 70, 400
FONT = 'C:/Windows/Fonts/arial.ttf'


def mask_of(im):
    a = np.asarray(im.convert('RGBA'), dtype=np.uint8)
    if a[..., 3].min() < 250:
        return a[..., 3] > 20
    rgb = a[..., :3].astype(np.int16)
    bg = np.median(np.stack([rgb[0, 0], rgb[0, -1], rgb[-1, 0], rgb[-1, -1]]), axis=0)
    return np.abs(rgb - bg[None, None, :]).max(axis=2) > 12


def cell(im, label, draw, x0, y0):
    global SHEET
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
    SHEET.paste(canvas, (x0, y0))
    draw.rectangle([x0, y0, x0 + CELL - 1, y0 + CELL - 1], outline=(228, 228, 228), width=2)
    draw.text((x0 + 10, y0 + 8), label, fill=(25, 25, 25), font=ImageFont.truetype(FONT, 17))


def main():
    out = {}
    for style, az in (('realistic', -28), ('anime', -40)):
        ref = HG / style / 'refs'
        rows = [
            [('ref front', ref / 'front.png'),
             ('old gray front', HG / style / 'full_p0.png'),
             ('rebuilt gray front', EY / style / 'eye_view_gray_front.png'),
             ('rebuilt colour front', EY / style / 'eye_view_front.png')],
            [('ref oblique', ref / 'oblique.png'),
             ('old gray oblique', HG / style / 'oblique_faceRIGHT.png'),
             ('rebuilt gray oblique', EY / style / 'eye_view_gray_oblique.png'),
             ('rebuilt colour oblique', EY / style / 'eye_view_oblique.png')],
        ]
        global SHEET
        sheet = Image.new('RGB', (CELL * 4, CELL * 2 + 40), (255, 255, 255))
        SHEET = sheet
        d = ImageDraw.Draw(sheet)
        d.text((10, 8), f'{style}: reference | old gray | rebuilt gray | rebuilt coloured  '
                        f'(oblique az={az}, nose->frame right)', fill=(10, 10, 10),
               font=ImageFont.truetype(FONT, 19))
        for r, row in enumerate(rows):
            for c, (label, p) in enumerate(row):
                if not p.exists():
                    d.text((c * CELL + 10, r * CELL + 90), 'MISSING\n' + p.name, fill=(200, 0, 0),
                           font=ImageFont.truetype(FONT, 16))
                    continue
                cell(Image.open(p), label, d, c * CELL, 40 + r * CELL)
        o = EY / style / f'eyes_compare_{style}.png'
        sheet.save(o, 'PNG')
        out[style] = str(o.relative_to(ROOT))
        print('EYES_SHEET_OK', style, out[style])
    (EY / 'compare-report.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()


