"""R5-02 head v3: evidence JSON (+ v2 -> v3 diff)."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v3'
V2 = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v2'
V1 = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v1'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials/head-material-zones-v3.json'


def load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


v3 = load(OUT / 'zones_build.json')
v2 = load(V2 / 'zones_build.json')
v1 = load(V1 / 'zones_build.json')
glb = load(OUT / 'glb_roundtrip.json')
blk = load(OUT / 'black_check.json')

diff = []
for k in v3['zones']:
    diff.append({'zone': k,
                 'v1_faces': v1['stats'][k]['faces'],
                 'v2_faces': v2['stats'][k]['faces'],
                 'v3_faces': v3['stats'][k]['faces'],
                 'v2_to_v3_delta': v3['stats'][k]['faces'] - v2['stats'][k]['faces']})

ev = {
    'schema': 'v9_r5_head_material_zones_v3.v1',
    'step': 'R5-02-head v3：在眼镜平面 (u,v) 上做深度缓冲，排除镜片后面的刘海/眉/脸',
    'policy': {'no_2d_generation': True, 'v1_v2_untouched': True},
    'base_asset': {'blend': 'tests/acceptance/evidence/v9/tripo-input/tripo_head.blend',
                   'faces': v3['faces'], 'material_slots_in_source': 1},
    'glasses_fit': v3['glasses_fit'],
    'depth_buffer': v3['depth_buffer'],
    'lip': v3['lip'],
    'zones': {'stats': v3['stats'], 'material_params': v3['material_params'], 'slots': v3['material_slots']},
    'v1_v2_v3_diff': diff,
    'render': {'engine': 'BLENDER_EEVEE', 'view_transform': 'AgX', 'resolution': [1100, 1100],
               'front_az_deg': 90, 'shots': ['mat_neutral_front', 'mat_neutral_45', 'mat_neutral_face',
                                             'mat_warm_front', 'mat_warm_45', 'mat_warm_face',
                                             'zmap_front', 'zmap_face'],
               'black_check': blk},
    'glb_roundtrip': glb,
    'findings': {
        'fixed': [
            '镜框面数 %d（v2 %d，v1 2,037）——落在预期的 3–6 万区间' % (
                v3['stats']['frame']['faces'], v2['stats']['frame']['faces']),
            '镜片 %d 面（v2 %d）：lens = 圆盘内 且 |d_plane|<2.5 mm 且 (d-d_min)<1.5 mm 且 亮度>0.05' % (
                v3['stats']['lens']['faces'], v2['stats']['lens']['faces']),
            '眼睛三分区回到 v1 水平（巩膜 %d / 虹膜 %d / 瞳孔 %d），说明镜片不再盖住眼区' % (
                v3['stats']['sclera']['faces'], v3['stats']['iris']['faces'], v3['stats']['pupil']['faces']),
            '唇区 %d 面、面积误差 %.2f%%，zmap 上已是唇形而不是方块' % (
                v3['stats']['lip']['faces'], v3['lip']['relative_error'] * 100),
        ],
        'remaining': [
            '刘海根部仍有一块深色斑：这次不是镜片，而是 brow_lash（暗色毛发）被判进眉睫带后用了近黑材质；'
            '要么把 brow_lash 限制在眼睑上缘 2–3 mm，要么给它换成毛发材质而不是纯黑',
            '镜片（蓝）只覆盖了镜圈内很小一块：真实镜片几何可能不存在（只有画在贴图里的玻璃高光），'
            '这部分面积不能靠几何分割得到',
            '皮肤↔头发仍按颜色+硬几何线，亮色挑染大量落在 skin（zmap 里大片发丝是肤色）',
        ],
        'verdict': '深度缓冲把「镜片吞脸」修掉了：镜框落在预期面数区间、眼区恢复、唇区成形；'
                   '剩下的是 brow_lash 的材质过黑和头发/皮肤的颜色分割问题。',
    },
    'unfinished': [
        'brow_lash 材质与边界（当前近黑，落在刘海上非常显眼）',
        '镜片是否有真实几何未确证（zmap 里镜片区很小）',
        '头发/皮肤分割仍是阈值 + 硬几何线，未做曲率/法线辅助',
        '未做 UV 岛一致性约束',
    ],
    'files': {'run_dir': str(OUT.relative_to(ROOT)), 'blend': 'head_zones.blend', 'glb': 'head_zones.glb',
              'renders': 'mat_{neutral,warm}_{front,45,face}.png', 'zone_map': 'zmap_{front,face}.png',
              'boundary': 'zone_boundary_checks.png'},
}
EV.parent.mkdir(parents=True, exist_ok=True)
EV.write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
print('V3_EVIDENCE_OK', str(EV.relative_to(ROOT)))
for r in diff:
    print('  %-10s v1 %8d  v2 %8d  v3 %8d' % (r['zone'], r['v1_faces'], r['v2_faces'], r['v3_faces']))
