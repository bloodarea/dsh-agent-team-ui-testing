"""R5 asset review: compose per-asset sheets, the two overviews and asset-review.json."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-asset-review-v1'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials/asset-review.json'
FONT = 'C:/Windows/Fonts/arial.ttf'
BG = (247, 247, 247)

KEYS = ['tripo-real-head', 'tripo-real-body', 'tripo-anime-head', 'tripo-anime-body',
        'hunyuan-real-head', 'hunyuan-anime-head', 'hunyuan-anime-painted',
        'r3-real-painted', 'r3-anime-painted', 'r2-head-bust', 'proc-real', 'proc-anime']
REALISTIC = ['tripo-real-head', 'tripo-real-body', 'hunyuan-real-head', 'r3-real-painted',
             'r2-head-bust', 'proc-real']
ANIME = ['tripo-anime-head', 'tripo-anime-body', 'hunyuan-anime-head', 'hunyuan-anime-painted',
         'r3-anime-painted', 'proc-anime']
FORMS = ['textured', 'clay', 'wire']
VIEWS = ['front', '45', 'side']


def load_cell(key, form, view):
    p = OUT / 'cells' / f'{key}_{form}_{view}.png'
    if not p.exists():
        return None
    im = Image.open(p).convert('RGBA')
    bg = Image.new('RGB', im.size, BG)
    bg.paste(im, mask=im.split()[3])
    return bg


def stats(key):
    p = OUT / f'stats_{key}.json'
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else {'key': key, 'error': 'no stats'}


def font(sz):
    return ImageFont.truetype(FONT, sz)


def sheet(key):
    s = stats(key)
    W, H = 420, 620
    pad, lab_l, lab_t, head = 10, 92, 30, 54
    total_w = lab_l + 3 * W + 4 * pad
    total_h = head + lab_t + 3 * H + 4 * pad
    img = Image.new('RGB', (total_w, total_h), (255, 255, 255))
    d = ImageDraw.Draw(img)
    title = f"{key}   ·   tris {s.get('tris', '?'):,}" if isinstance(s.get('tris'), int) else key
    bits = []
    if 'verts' in s:
        bits.append(f"verts {s['verts']:,}")
    bits.append(f"uv {s.get('uv_layers', '?')}")
    bits.append(f"tex {('yes' if s.get('has_texture') else 'no')}")
    bits.append(f"slots {s.get('material_slots', '?')}")
    if s.get('islands') is not None:
        bits.append(f"islands {s['islands']}")
    d.text((pad, 8), title, fill=(15, 15, 15), font=font(19))
    d.text((pad, 32), '   '.join(bits), fill=(80, 80, 80), font=font(14))
    for j, v in enumerate(VIEWS):
        d.text((lab_l + pad + j * (W + pad) + 6, head + 6), v, fill=(30, 30, 30), font=font(15))
    for i, f in enumerate(FORMS):
        y = head + lab_t + i * (H + pad)
        d.text((pad, y + H // 2 - 10), f, fill=(30, 30, 30), font=font(16))
        for j, v in enumerate(VIEWS):
            cell = load_cell(key, f, v)
            x = lab_l + pad + j * (W + pad)
            if cell is None:
                d.rectangle([x, y, x + W, y + H], outline=(220, 120, 120), width=2)
                d.text((x + 10, y + 10), 'missing', fill=(200, 0, 0), font=font(14))
            else:
                img.paste(cell, (x, y))
                d.rectangle([x, y, x + W, y + H], outline=(228, 228, 228), width=1)
    img.save(OUT / f'sheet_{key}.png', 'PNG')


def overview(keys, name):
    W, H = 300, 443
    pad, lab_l, lab_t, head = 8, 86, 26, 40
    total_w = lab_l + len(keys) * (W + pad)
    total_h = head + lab_t + 3 * H + 4 * pad
    img = Image.new('RGB', (total_w, total_h), (255, 255, 255))
    d = ImageDraw.Draw(img)
    d.text((pad, 8), f'{name}: front view, three forms', fill=(10, 10, 10), font=font(18))
    for j, k in enumerate(keys):
        x = lab_l + pad + j * (W + pad)
        d.text((x + 4, head + 5), k, fill=(40, 40, 40), font=font(13))
    for i, f in enumerate(FORMS):
        y = head + lab_t + i * (H + pad)
        d.text((pad, y + H // 2), f, fill=(30, 30, 30), font=font(15))
        for j, k in enumerate(keys):
            cell = load_cell(k, f, 'front')
            x = lab_l + pad + j * (W + pad)
            if cell is None:
                d.rectangle([x, y, x + W, y + H], outline=(220, 120, 120), width=2)
                continue
            img.paste(cell.resize((W, H), Image.LANCZOS), (x, y))
            d.rectangle([x, y, x + W, y + H], outline=(230, 230, 230), width=1)
    img.save(OUT / f'{name}.png', 'PNG')


def note_for(s):
    notes = []
    if s.get('error'):
        return [s['error']]
    if not s.get('has_texture'):
        notes.append('无贴图（textured 行用原材质/纯色）')
    if s.get('uv_layers', 0) == 0:
        notes.append('无 UV')
    if s.get('islands') == 1:
        notes.append('单连通')
    elif isinstance(s.get('islands'), int) and s['islands'] > 1:
        notes.append(f"{s['islands']} 个连通域")
    if isinstance(s.get('tris'), int) and s['tris'] > 500000:
        notes.append('高面数')
    if isinstance(s.get('tris'), int) and s['tris'] < 20000:
        notes.append('低模')
    return notes


def main():
    for k in KEYS:
        sheet(k)
        print('sheet', k)
    overview(REALISTIC, 'overview_realistic')
    overview(ANIME, 'overview_anime')
    rows = []
    for k in KEYS:
        s = stats(k)
        rows.append({**{f: s.get(f) for f in ('key', 'path', 'exists', 'objects', 'verts', 'tris',
                                              'uv_layers', 'has_texture', 'texture_sizes',
                                              'material_slots', 'islands', 'islands_note',
                                              'bbox_before_norm', 'size_before_norm', 'normalise',
                                              'wire_proxy', 'cells', 'render_s', 'error')},
                     'notes': note_for(s)})
    payload = {'schema': 'v9_r5_asset_review.v1',
               'step': '基础 3D 资产选型评审包：12 资产 × 3 形态 × 3 视角',
               'camera': {'type': 'orthographic', 'ortho_scale': 1.20,
                          'normalise': 'bbox height -> 1.0, centred at origin',
                          'views_deg': {'front': 0, '45': -45, 'side': -90},
                          'front_azimuth_override': 'tripo-* = 90° (asset faces +X); others 0°'},
               'forms': {'textured': "asset's own materials",
                         'clay': 'matte grey base 0.55 / roughness 0.8',
                         'wire': 'duplicate -> decimate to 8k tris -> Wireframe modifier, tube 0.0009'},
               'render': {'engine': 'BLENDER_EEVEE', 'samples': 8, 'cell': [420, 620],
                          'background': 'transparent, composited on #F7F7F7'},
               'assets': rows,
               'overviews': ['overview_realistic.png', 'overview_anime.png'],
               'sheets': [f'sheet_{k}.png' for k in KEYS]}
    EV.parent.mkdir(parents=True, exist_ok=True)
    EV.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print('ASSET_REVIEW_OK', len(rows), 'assets')


if __name__ == '__main__':
    main()
