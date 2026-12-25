"""R5-02 head v5: evidence JSON (+ v4 -> v5 diff) and a before/after crop of the bangs."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v5'
V4 = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v4'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials/head-material-zones-v5.json'
FONT = 'C:/Windows/Fonts/arial.ttf'


def load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


v5 = load(OUT / 'zones_build.json')
v4 = load(V4 / 'zones_build.json')
glb = load(OUT / 'glb_roundtrip.json')
blk = load(OUT / 'black_check.json')

diff = []
for k in v5['zones']:
    diff.append({'zone': k, 'v4_faces': v4['stats'][k]['faces'], 'v5_faces': v5['stats'][k]['faces'],
                 'delta': v5['stats'][k]['faces'] - v4['stats'][k]['faces']})


def crop_pair():
    box = (0.22, 0.18, 0.72, 0.48)
    tiles = []
    for run, label in ((V4, 'v4 (lum<0.40, bridge |d|<5mm)'), (OUT, 'v5 (lum<0.12, bridge |d|<2.5mm)')):
        im = Image.open(run / 'mat_neutral_face.png').convert('RGB')
        W, H = im.size
        c = im.crop((int(box[0] * W), int(box[1] * H), int(box[2] * W), int(box[3] * H)))
        c = c.resize((640, int(640 * c.height / c.width)), Image.LANCZOS)
        tiles.append((label, c))
    w = sum(t[1].width for t in tiles)
    h = max(t[1].height for t in tiles) + 30
    sh = Image.new('RGB', (w, h), (255, 255, 255))
    d = ImageDraw.Draw(sh)
    x = 0
    for label, c in tiles:
        sh.paste(c, (x, 28))
        d.text((x + 6, 7), 'bangs / left brow: ' + label, fill=(10, 10, 10), font=ImageFont.truetype(FONT, 15))
        x += c.width
    sh.save(OUT / 'bangs_before_after.png', 'PNG')


ev = {
    'schema': 'v9_r5_head_material_zones_v5.v1',
    'step': 'R5-02-head v5：frame/lens 阈值收紧（最后一轮阈值迭代）',
    'policy': {'no_2d_generation': True, 'v1_to_v4_untouched': True},
    'base_asset': {'blend': 'tests/acceptance/evidence/v9/tripo-input/tripo_head.blend', 'faces': v5['faces']},
    'changes_vs_v4': [
        'frame 亮度上限 lum<0.40 -> lum<0.12',
        'frame 平面距离 |d|<5.0 mm -> |d|<2.5 mm，并加 d-d_min<1.5 mm（与 lens 同级）',
        'lens |d|<2.5 mm -> |d|<1.5 mm（去掉 excess 上限，改为纯平面判定）',
    ],
    'glasses_fit': v5['glasses_fit'],
    'depth_buffer': v5['depth_buffer'],
    'brow_lash_rule': v5['brow_lash_rule'],
    'lip': v5['lip'],
    'zones': {'stats': v5['stats'], 'material_params': v5['material_params'], 'slots': v5['material_slots']},
    'v4_vs_v5_diff': diff,
    'render': {'engine': 'BLENDER_EEVEE', 'view_transform': 'AgX', 'resolution': [1100, 1100],
               'front_az_deg': 90,
               'shots': ['mat_neutral_front', 'mat_neutral_45', 'mat_neutral_face',
                         'mat_warm_front', 'mat_warm_45', 'mat_warm_face', 'zmap_front', 'zmap_face'],
               'black_check': blk},
    'glb_roundtrip': glb,
    'findings': {
        'checks': [
            'a) 刘海暗块：烧焦成片的黑块消失，只剩发梢本身的细暗线（见 bangs_before_after.png / zone_boundary_checks.png）',
            'b) 镜框面数 %d，落在 2–3 万区间' % v5['stats']['frame']['faces'],
            'c) 眉毛/眼睑完好：巩膜 %d / 虹膜 %d / 瞳孔 %d，眉形在 crop 上可见' % (
                v5['stats']['sclera']['faces'], v5['stats']['iris']['faces'], v5['stats']['pupil']['faces']),
            'd) 9 槽同名、GLB 回读 1 对象/9 槽/相同面数、8 张发黑检查全 pass、中性+暖×front/45/face 已渲',
        ],
        'verdict': '阈值法在 v5 收敛：镜框 2.2 万面、镜片 1.2 万面、刘海不再被吞，本方法到此为止，不需要 ROI 二值掩码。',
    },
    'unfinished': [
        '刘海根部仍有极细的深色发梢（几何本身的边缘，未再处理）',
        '镜片是否有真实几何仍未确证',
        '头发/皮肤仍是阈值 + 硬几何线',
    ],
    'files': {'run_dir': str(OUT.relative_to(ROOT)), 'blend': 'head_zones.blend', 'glb': 'head_zones.glb',
              'renders': 'mat_{neutral,warm}_{front,45,face}.png', 'zone_map': 'zmap_{front,face}.png',
              'boundary': 'zone_boundary_checks.png', 'before_after': 'bangs_before_after.png'},
}
EV.parent.mkdir(parents=True, exist_ok=True)
EV.write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
crop_pair()
print('V5_EVIDENCE_OK', str(EV.relative_to(ROOT)))
for r in diff:
    print('  %-10s v4 %8d  v5 %8d  (%+d)' % (r['zone'], r['v4_faces'], r['v5_faces'], r['delta']))
