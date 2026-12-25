"""R5-02 head v7: evidence JSON (lighting softening + lip tint) with v6 -> v7 metrics."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v7'
V6 = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v6'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials/head-material-zones-v7.json'


def load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


v7 = load(OUT / 'zones_build.json')
v6 = load(V6 / 'zones_build.json')
blk = load(OUT / 'black_check.json')
glb = load(OUT / 'glb_roundtrip.json')
ml = load(OUT / 'shadow_and_lip.json')

diff = [{'zone': k, 'v6_faces': v6['stats'][k]['faces'], 'v7_faces': v7['stats'][k]['faces']} for k in v7['zones']]
m = ml['versions']
lip_ref = ml.get('reference_dc05', {}).get('lip_auto', {}).get('mean_rgb')

ev = {
    'schema': 'v9_r5_head_material_zones_v7.v1',
    'step': 'R5-02-head v7：软主光 + 皮肤提亮 + 唇色修正（几何分区与 v6 完全一致）',
    'policy': {'no_2d_generation': True, 'v1_to_v6_untouched': True},
    'zones_unchanged': '分区规则、面数与 v6 完全相同（本版只改灯光与材质）',
    'v6_vs_v7_zones': diff,
    'light_rig': {
        'v6': {'key': {'energy': 460, 'size': 2.0, 'pos': [-2.4, -3.4, 3.0]},
               'fill': {'energy': 230, 'size': 2.4, 'pos': [2.4, -3.0, 2.2]},
               'rim': {'energy': 300, 'size': 2.0, 'pos': [0.6, 2.6, 3.0]},
               'note': '能量与尺寸都乘 k^2 / k，k = 头高/1.7'},
        'v7': {'key': {'energy': 300, 'size': 4.4, 'pos': [-2.4, -3.4, 3.0]},
               'fill': {'energy': 420, 'size': 3.6, 'pos': [2.4, -3.0, 2.2]},
               'rim': {'energy': 300, 'size': 2.0, 'pos': [0.6, 2.6, 3.0]},
               'change': 'Key 能量 -35%、尺寸 +120%；Fill 能量 +83%、尺寸 +50%（软阴影）'},
        'warm_pass': 'Key 颜色 (1.0,0.80,0.60)、Fill (0.85,0.90,1.0)，与 v6 相同',
    },
    'material_changes': {
        'skin': {'base_color': 'Color 贴图 × 1.12', 'sss': 0.12, 'sss_v7': 0.06, 'roughness': 0.48},
        'lip': {'base_color': 'Color 贴图 × 1.15（无额外饱和度）', 'roughness': 0.40,
                'note': '第一版试过 ×1.15 + saturation 1.25，结果 G/B 掉到 0.18/0.11（比参考还偏橙），已回退'},
    },
    'metrics': {
        'cheek_over_nose': {k: m[k]['cheek_over_nose'] for k in m},
        'chin_over_nose': {k: m[k]['chin_over_nose'] for k in m},
        'cheek_p90_over_p10': {k: m[k]['cheek_L']['p90_p10'] for k in m},
        'lip_mean_rgb': {k: m[k]['lip_auto']['mean_rgb'] for k in m},
        'lip_reference_dc05': lip_ref,
        'verdict': '灯光软化后 cheek/nose 1.519 → 1.510（基本不动）、cheek 内 p90/p10 恒为 1.07 → '
                   '脸颊/下巴那条硬阴影带不是灯光造成的，是 Tripo 烘进 base color 的明暗（贴图里就有）。'
                   '把 Key 从 460k/2.0 改到 300k/4.4、Fill 230k→420k 只让整体更平，没有消除那条带。',
        'lip_delta': 'v6 (0.618,0.286,0.273) → v7 (0.645,0.309,0.295)，参考 (0.707,0.280,0.271)：'
                     '红通道从 -12.6% 收到 -8.8%，G/B 略高 0.03/0.02；纯 ×1.15 已到上限，'
                     '再提红会把 G/B 一起推高，除非改成只抬 R 通道',
    },
    'checks': {'black_check': blk, 'glb_roundtrip': glb,
               'shots': ['mat_neutral_front', 'mat_neutral_45', 'mat_neutral_face',
                         'mat_warm_front', 'mat_warm_45', 'mat_warm_face']},
    'unfinished': [
        '脸颊/下巴硬阴影带：贴图烘焙问题，材质层无法消除，需要重绘 base color 或加烘焙补偿',
        '唇色仍差 8.8% 红通道（需要只抬 R 的曲线，或按参考色直接替换）',
        'SSS 减半后近景皮肤略平（可接受，但未做 A/B 量化）',
    ],
    'files': {'run_dir': str(OUT.relative_to(ROOT)), 'blend': 'head_zones.blend', 'glb': 'head_zones.glb',
              'metrics': 'shadow_and_lip.json', 'renders': 'mat_{neutral,warm}_{front,45,face}.png'},
}
EV.parent.mkdir(parents=True, exist_ok=True)
EV.write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
print('V7_EVIDENCE_OK', str(EV.relative_to(ROOT)))
for k in ('v6_neutral', 'v7_neutral'):
    print('  %-12s cheek/nose %.3f  lip %s' % (k, m[k]['cheek_over_nose'], m[k]['lip_auto']['mean_rgb']))
print('  reference lip', lip_ref)
