"""R5 asset review v3: compose sheets (textured/clay from v2 + wire from v3) and overviews."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[4]
V2 = ROOT / 'tests/acceptance/runs/v9-r5-asset-review-v2/cells'
V3 = ROOT / 'tests/acceptance/runs/v9-r5-asset-review-v3'
CELLS = V3 / 'cells'
FONT = 'C:/Windows/Fonts/arial.ttf'
BG = (247, 247, 247)

KEYS = ['tripo-real-head', 'tripo-real-body', 'tripo-anime-head', 'tripo-anime-body',
        'hunyuan-real-head', 'hunyuan-anime-head', 'hunyuan-anime-painted',
        'r3-real-painted', 'r3-anime-painted', 'r2-head-bust', 'proc-real', 'proc-anime']
REALISTIC = ['tripo-real-head', 'tripo-real-body', 'hunyuan-real-head', 'r3-real-painted',
             'r2-head-bust', 'proc-real']
ANIME = ['tripo-anime-head', 'tripo-anime-body', 'hunyuan-anime-head', 'hunyuan-anime-painted',
         'r3-anime-painted', 'proc-anime']


def font(sz):
    return ImageFont.truetype(FONT, sz)


def load(p):
    im = Image.open(p).convert('RGBA')
    bg = Image.new('RGB', im.size, BG)
    bg.paste(im, mask=im.split()[3])
    return bg


def fit(im, w, h):
    """letterbox into w x h keeping aspect"""
    r = min(w / im.width, h / im.height)
    nw, nh = max(1, int(im.width * r)), max(1, int(im.height * r))
    return im.resize((nw, nh), Image.LANCZOS)


def sheet(key):
    st = json.loads((V3 / f'edge_{key}_all.json').read_text(encoding='utf-8')) if (V3 / f'edge_{key}_all.json').exists() else {}
    W, H = 420, 620
    pad, lab_l, lab_t, head = 10, 92, 30, 58
    total_w = lab_l + 4 * (W + pad) + pad
    total_h = head + lab_t + 3 * (H + pad) + pad
    img = Image.new('RGB', (total_w, total_h), (255, 255, 255))
    d = ImageDraw.Draw(img)
    topo = st.get('topology', {})
    title = f"{key}   ·   {topo.get('tri', 0) + topo.get('quad', 0) + topo.get('ngon', 0):,} faces"
    d.text((pad, 6), title, fill=(15, 15, 15), font=font(19))
    sub = f"tri {topo.get('tri', 0):,} / quad {topo.get('quad', 0):,} / ngon {topo.get('ngon', 0):,}   " \
          f"quad {topo.get('quad_ratio', 0) * 100:.1f}%"
    d.text((pad, 32), sub, fill=(80, 80, 80), font=font(13))

    cols3 = ['front', '45', 'side']
    for j, v in enumerate(cols3):
        d.text((lab_l + pad + j * (W + pad) + 6, head + 6), v, fill=(30, 30, 30), font=font(15))

    # rows textured / clay from v2
    for i, form in enumerate(['textured', 'clay']):
        y = head + lab_t + i * (H + pad)
        d.text((pad, y + H // 2 - 10), form, fill=(30, 30, 30), font=font(16))
        for j, v in enumerate(cols3):
            p = V2 / f'{key}_{form}_{v}.png'
            x = lab_l + pad + j * (W + pad)
            if p.exists():
                img.paste(fit(load(p), W, H), (x, y))
            d.rectangle([x, y, x + W, y + H], outline=(228, 228, 228), width=1)

    # wire row from v3: full / face / eye / joint
    y = head + lab_t + 2 * (H + pad)
    d.text((pad, y + H // 2 - 10), 'wire', fill=(30, 30, 30), font=font(16))
    for j, v in enumerate(['wire full', 'wire face', 'wire eye', 'wire joint']):
        tx = lab_l + pad + j * (W + pad) + 6
        d.rectangle([tx - 3, y + 4, tx + 92, y + 24], fill=(255, 255, 255))
        d.text((tx, y + 5), v, fill=(30, 30, 30), font=font(15))
    for j, v in enumerate(['full', 'face', 'eye', 'joint']):
        p = CELLS / f'{key}_{v}_wire.png'
        x = lab_l + pad + j * (W + pad)
        if p.exists():
            im = fit(load(p), W, H)
            img.paste(im, (x + (W - im.width) // 2, y + (H - im.height) // 2))
        else:
            d.rectangle([x, y, x + W, y + H], outline=(220, 120, 120), width=2)
            d.text((x + 10, y + 10), 'missing', fill=(200, 0, 0), font=font(14))
        d.rectangle([x, y, x + W, y + H], outline=(228, 228, 228), width=1)
    img.save(V3 / f'sheet_{key}.png', 'PNG')


def overview(keys, name):
    CW, CH = 260, 386
    pad, lab_l, lab_t, head = 8, 86, 30, 44
    cols = ['textured', 'clay', 'wire full', 'wire face', 'wire eye', 'wire joint']
    img = Image.new('RGB', (lab_l + len(cols) * (CW + pad) + pad,
                            head + lab_t + len(keys) * (CH + pad) + pad), (255, 255, 255))
    d = ImageDraw.Draw(img)
    d.text((pad, 8), f'{name}: per asset — textured / clay / wire full / face / eye / joint',
           fill=(10, 10, 10), font=font(17))
    for j, c in enumerate(cols):
        d.text((lab_l + pad + j * (CW + pad) + 4, head + 6), c, fill=(30, 30, 30), font=font(14))
    for i, k in enumerate(keys):
        y = head + lab_t + i * (CH + pad)
        d.text((pad, y + CH // 2), k, fill=(20, 20, 20), font=font(13))
        for j, c in enumerate(cols):
            x = lab_l + pad + j * (CW + pad)
            if c in ('textured', 'clay'):
                p = V2 / f'{k}_{c}_front.png'
            else:
                p = CELLS / f"{k}_{c.split()[1]}_wire.png"
            if p.exists():
                im = fit(load(p), CW, CH)
                img.paste(im, (x + (CW - im.width) // 2, y + (CH - im.height) // 2))
            d.rectangle([x, y, x + CW, y + CH], outline=(230, 230, 230), width=1)
    img.save(V3 / f'{name}.png', 'PNG')


def main():
    for k in KEYS:
        sheet(k)
    overview(REALISTIC, 'overview_realistic')
    overview(ANIME, 'overview_anime')
    print('COMPOSE_V3_OK')


if __name__ == '__main__':
    main()
