"""R5-02 head v2: evidence JSON (+ v1 vs v2 diff table)."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v2'
V1 = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v1'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials/head-material-zones-v2.json'


def load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


v2 = load(OUT / 'zones_build.json')
v1 = load(V1 / 'zones_build.json')
glb = load(OUT / 'glb_roundtrip.json')
blk = load(OUT / 'black_check.json')

z1, z2 = v1['stats'], v2['stats']
diff = []
for k in v2['zones']:
    diff.append({'zone': k, 'v1_faces': z1[k]['faces'], 'v2_faces': z2[k]['faces'],
                 'delta': z2[k]['faces'] - z1[k]['faces'],
                 'v1_ratio_pct': round(z1[k]['face_ratio'] * 100, 4),
                 'v2_ratio_pct': round(z2[k]['face_ratio'] * 100, 4)})

ev = {
    'schema': 'v9_r5_head_material_zones_v2.v1',
    'step': 'R5-02-head v2：眼镜平面/镜圈拟合 + 唇区收紧（不覆盖 v1）',
    'policy': {'no_2d_generation': True, 'v1_untouched': True},
    'base_asset': {'blend': 'tests/acceptance/evidence/v9/tripo-input/tripo_head.blend',
                   'faces': v2['faces'], 'material_slots_in_source': 1},
    'glasses_fit': v2['glasses_fit'],
    'lip': v2['lip'],
    'zones': {'stats': z2, 'material_params': v2['material_params'],
              'slots': v2['material_slots']},
    'v1_vs_v2_diff': diff,
    'render': {'engine': 'BLENDER_EEVEE', 'view_transform': 'AgX', 'resolution': [1100, 1100],
               'front_az_deg': 90, 'lights': '3-point area lights (key/fill/rim), warm pass uses a warm key',
               'shots': ['mat_neutral_front', 'mat_neutral_45', 'mat_neutral_face',
                         'mat_warm_front', 'mat_warm_45', 'mat_warm_face', 'zmap_front', 'zmap_face'],
               'black_check': blk},
    'glb_roundtrip': glb,
    'findings': {
        'fixed': [
            '镜框面数从 2,037 → %d（×%.1f），不再是一层薄片；镜圈由圆拟合半径 %.4f + 实测 rim 宽 %.4f 决定' % (
                z2['frame']['faces'], z2['frame']['faces'] / max(1, z1['frame']['faces']),
                v2['glasses_fit']['lens_radius_mean'], v2['glasses_fit']['rim_width']),
            '镜片区 %d 面（v1 %d），由「到眼镜平面 |d|<1.5 mm 且径向 <= r」解析判定，不再用 |y|/|z| 硬裁' % (
                z2['lens']['faces'], z1['lens']['faces']),
            '唇区从 %d 面收到 %d 面，面积误差 %.2f%%（自适应椭圆 + 红度阈值搜索，目标 = 真人唇 10 cm² × 尺度²）' % (
                z1['lip']['faces'], z2['lip']['faces'], v2['lip']['relative_error'] * 100),
        ],
        'still_broken': [
            '镜片/镜框仍会漏到刘海上：眼镜平面与脸几乎平行，「平面薄板 + 径向」判据在 3D 上等价于穿过头部的圆柱环，'
            '刘海上落在圆盘投影内且距平面 <1.5 mm 的面被误判成镜片，渲染里表现为眼镜周围一圈深色斑（见 mat_*_face.png）。'
            '根本解法需要按 (u,v) 做深度缓冲/可见性判断（只取每个投影像素最前面的面），本轮没做。',
            '镜框 53k 面里仍混有非镜框面（rim 环带沿平面法向裁剪后，鼻梁两侧仍有溢出）',
        ],
        'verdict': '镜框面数与唇区面积两项指标修好了，但镜片/镜框的「空间外溢」没修好：'
                   '解析面/圆判据不足以区分贴合脸部的镜片与刘海，需要逐像素可见性判断。',
    },
    'unfinished': [
        '镜片/镜框未做 (u,v) 深度缓冲可见性筛选（当前最直接的残留缺陷）',
        '镜腿未单独建区（只按 |y| 距离带混在 frame 里）',
        '未做 UV 岛一致性约束；唇区参考面积是「10 cm² × 尺度²」的解剖学估计，不是逐像素 ground truth',
    ],
    'files': {'run_dir': str(OUT.relative_to(ROOT)),
              'blend': 'head_zones.blend', 'glb': 'head_zones.glb',
              'renders': 'mat_{neutral,warm}_{front,45,face}.png', 'zone_map': 'zmap_{front,face}.png',
              'boundary': 'zone_boundary_checks.png', 'v1_run': str(V1.relative_to(ROOT))},
}
EV.parent.mkdir(parents=True, exist_ok=True)
EV.write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
print('V2_EVIDENCE_OK', str(EV.relative_to(ROOT)))
for row in diff:
    print('  %-10s v1 %8d  v2 %8d  delta %+8d' % (row['zone'], row['v1_faces'], row['v2_faces'], row['delta']))
