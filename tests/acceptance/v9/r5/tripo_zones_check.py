"""R5-02 head: black-check every render + crop the 3 boundary spot-checks."""
import sys
sys.dont_write_bytecode = True

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[4]
import argparse
OUT = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v1'
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
import texture_content_report as tcr  # noqa: E402

FONT = 'C:/Windows/Fonts/arial.ttf'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--run', default='v9-r5-material-head-v1')
    args = ap.parse_args()
    global OUT
    OUT = ROOT / 'tests/acceptance/runs' / args.run
    imgs = sorted(p.name for p in OUT.glob('*.png') if p.name.startswith(('mat_', 'zmap_')))
    checks = {}
    for n in imgs:
        r = tcr.analyze_image_file(OUT / n)
        c = r['content']
        checks[n] = {'verdict': r['verdict'], 'classification': r['classification'],
                     'mean': c.get('mean'), 'std': c.get('std'), 'uniqueColors': c.get('uniqueColors'),
                     'reasons': r['reasons']}
    (OUT / 'black_check.json').write_text(json.dumps(checks, ensure_ascii=False, indent=2), encoding='utf-8')

    # 3 boundary spot checks, cropped from the zone map
    zm_path = OUT / 'zmap_face.png'
    if not zm_path.exists():
        zm_path = OUT / 'zmap_front.png'
    if not zm_path.exists():
        print('BLACK_CHECK_ONLY' if False else 'NO_ZMAP_SKIP_CROPS')
        return
    zm = Image.open(zm_path)
    W, H = zm.size
    crops = {
        'boundary_1_left_brow_no_black': (0.30, 0.22, 0.62, 0.48),
        'boundary_2_frame_vs_lens': (0.18, 0.28, 0.50, 0.55),
        'boundary_3_lip_zone': (0.30, 0.62, 0.66, 0.86),
    }
    sheet_w = 0
    tiles = []
    for name, (x0, y0, x1, y1) in crops.items():
        c = zm.crop((int(x0 * W), int(y0 * H), int(x1 * W), int(y1 * H)))
        c = c.resize((520, int(520 * c.height / c.width)), Image.LANCZOS)
        tiles.append((name, c))
        sheet_w += c.width
    hh = max(t[1].height for t in tiles) + 34
    sheet = Image.new('RGB', (sheet_w, hh), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    x = 0
    for name, c in tiles:
        sheet.paste(c, (x, 30))
        d.text((x + 6, 8), name, fill=(10, 10, 10), font=ImageFont.truetype(FONT, 15))
        x += c.width
    sheet.save(OUT / 'zone_boundary_checks.png', 'PNG')
    print('BLACK_CHECK_OK', json.dumps({k: v['verdict'] for k, v in checks.items()}))
    print('BOUNDARY_OK zone_boundary_checks.png')


if __name__ == '__main__':
    main()


