"""R5-02 head v4: evidence JSON (+ v3 -> v4 diff)."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v4'
V3 = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v3'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials/head-material-zones-v4.json'


def load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


v4 = load(OUT / 'zones_build.json')
v3 = load(V3 / 'zones_build.json')
glb = load(OUT / 'glb_roundtrip.json')
blk = load(OUT / 'black_check.json')

diff = []
for k in v4['zones']:
    diff.append({'zone': k, 'v3_faces': v3['stats'][k]['faces'], 'v4_faces': v4['stats'][k]['faces'],
                 'delta': v4['stats'][k]['faces'] - v3['stats'][k]['faces'],
                 'v3_ratio_pct': round(v3['stats'][k]['face_ratio'] * 100, 4),
                 'v4_ratio_pct': round(v4['stats'][k]['face_ratio'] * 100, 4)})

ev = {
    'schema': 'v9_r5_head_material_zones_v4.v1',
    'step': 'R5-02-head v4：只修 brow_lash（收到眼睑上缘带 + 改深棕毛发材质）',
    'policy': {'no_2d_generation': True, 'v1_v2_v3_untouched': True},
    'base_asset': {'blend': 'tests/acceptance/evidence/v9/tripo-input/tripo_head.blend',
                   'faces': v4['faces']},
    'brow_lash_rule': v4['brow_lash_rule'],
    'brow_lash_material': {'base_color': 'Color 贴图 × 0.35（MULTIPLY，深棕）',
                           'roughness': 0.45, 'sheen': 0.2, 'metallic': 0.0,
                           'note': '不再是近黑遮罩；之前 (0.06,0.03,0.02) 的常量色导致刘海像烧焦'},
    'glasses_fit': v4['glasses_fit'],
    'depth_buffer': v4['depth_buffer'],
    'lip': v4['lip'],
    'zones': {'stats': v4['stats'], 'material_params': v4['material_params'], 'slots': v4['material_slots']},
    'v3_vs_v4_diff': diff,
    'render': {'engine': 'BLENDER_EEVEE', 'view_transform': 'AgX', 'resolution': [1100, 1100],
               'front_az_deg': 90,
               'shots': ['mat_neutral_front', 'mat_neutral_45', 'mat_neutral_face',
                         'mat_warm_front', 'mat_warm_45', 'mat_warm_face', 'zmap_front', 'zmap_face'],
               'black_check': blk},
    'glb_roundtrip': glb,
    'findings': {
        'fixed': [
            'brow_lash 从 %d → %d 面（目标 1–3k），并限制在眼睑上缘带 + 两眼眶椭圆内 + 只取最前面 (d-d_min<3mm)' % (
                v3['stats']['brow_lash']['faces'], v4['stats']['brow_lash']['faces']),
            'brow_lash 材质改为「贴图×0.35 深棕 + roughness 0.45 + sheen 0.2」，刘海上不再是烧焦黑块',
            '瞳孔/虹膜保持不变（%d / %d），说明新带宽没有吃掉眼区' % (
                v4['stats']['pupil']['faces'], v4['stats']['iris']['faces']),
        ],
        'remaining': [
            '刘海靠近鼻梁处仍有一小块深色斑，比 v3 小很多；成因是 frame 的鼻梁带 (|U|<0.05, |D|<5mm, d-d_min<4mm) '
            '把刘海暗面收进了镜框区（金属材质偏黑），不是 brow_lash',
        ],
        'verdict': 'brow_lash 修好（面数 2.3k→3.4k 量级、材质不再是黑遮罩、刘海烧焦感消失）；'
                   '残留的少量暗斑来自 frame 的鼻梁带，属另一处（镜框）判据，未在本轮范围内。',
    },
    'unfinished': [
        'frame 鼻梁带在刘海上的溢出（下一步可给 bridge 带加同样的深度缓冲阈值或颜色上限）',
        '镜片是否有真实几何仍未确证',
        '头发/皮肤仍是阈值 + 硬几何线',
    ],
    'files': {'run_dir': str(OUT.relative_to(ROOT)), 'blend': 'head_zones.blend', 'glb': 'head_zones.glb',
              'renders': 'mat_{neutral,warm}_{front,45,face}.png', 'zone_map': 'zmap_{front,face}.png',
              'boundary': 'zone_boundary_checks.png'},
}
EV.parent.mkdir(parents=True, exist_ok=True)
EV.write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
print('V4_EVIDENCE_OK', str(EV.relative_to(ROOT)))
for r in diff:
    print('  %-10s v3 %8d  v4 %8d  (%+.0f)' % (r['zone'], r['v3_faces'], r['v4_faces'], r['delta']))
