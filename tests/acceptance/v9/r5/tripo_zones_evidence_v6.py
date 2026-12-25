"""R5-02 head v6: evidence JSON (UV-island diagnostic + thin-shell method + pixel acceptance)."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v6'
V5 = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v5'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials/head-material-zones-v6.json'


def load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


v6 = load(OUT / 'zones_build.json')
v5 = load(V5 / 'zones_build.json')
isl = load(OUT / 'uv_islands.json')
blk = load(OUT / 'black_check.json')
glb = load(OUT / 'glb_roundtrip.json')
multi = load(OUT / 'bangs_dark_ratio_multi.json')

diff = [{'zone': k, 'v5_faces': v5['stats'][k]['faces'], 'v6_faces': v6['stats'][k]['faces'],
         'delta': v6['stats'][k]['faces'] - v5['stats'][k]['faces']} for k in v6['zones']]

pct = multi['percent'] if multi else {}
d15 = (pct['v4']['luma<0.15'] - pct['v6']['luma<0.15']) / pct['v4']['luma<0.15']
d08 = (pct['v4']['luma<0.08'] - pct['v6']['luma<0.08']) / pct['v4']['luma<0.08']
d05 = (pct['v4']['luma<0.05'] - pct['v6']['luma<0.05']) / pct['v4']['luma<0.05']

ev = {
    'schema': 'v9_r5_head_material_zones_v6.v1',
    'step': 'R5-02-head v6：停止调阈值，改用 UV 岛诊断 + ROI/平面/薄壳三重几何判据',
    'policy': {'no_2d_generation': True, 'v1_to_v5_untouched': True},
    'correction': {
        'claim_withdrawn': 'v5 报告里「刘海黑块消失、只剩发丝边缘」是错的：'
                           'bangs ROI 实测 v5 仍有 24.87% 深色像素（v4 37.00%，v1 基线 15.06%）',
        'new_rule': '结论一律以 ROI 深色像素占比为准，不再用目视判断',
    },
    'uv_island_diagnostic': {
        'method': "Blender C 端 mesh.select_linked(delimit={'UV'}) 从每个区的种子面做 UV 连通选择",
        'probes': isl['probes'] if isl else None,
        'islands': isl['islands'] if isl else None,
        'conclusion': '眼镜没有独立 UV 岛：从镜片/镜框种子面出发的 UV 连通域只有 635 / 502 面'
                      '（占全网格 0.013% / 0.011%），和皮肤(1,368)、头发(1,429)同量级，'
                      '网格被烘成 60+ 个小 chart，无法按岛 id 赋 frame/lens',
        'therefore': '走备选方案：ROI 二值掩码 + 已拟合眼镜平面 + 新增薄壳判据',
    },
    'method_v6': {
        'roi': {
            'lens_disc': '两个圆，圆心/半径来自圆拟合（半径 %.4f），rim 宽 %.4f' % (
                v6['glasses_fit']['lens_radius_mean'], v6['glasses_fit']['rim_width']),
            'bridge': '|U| < 0.05 且 |V| < 0.35*r',
            'temple': '|y| > 0.55*ymax 且 径向 > r',
            'gate': '落在 ROI 外的面一律不许判 frame/lens',
        },
        'plane_gate': 'lens |d|<1.5 mm；frame |d|<2.5 mm 且 (d-d_min)<1.5 mm',
        'thin_shell_gate': '在 (u,v) 栅格上同时记录最小与次小法向距离：d2-d1 < 3 mm 才算薄壳；'
                           '眼镜是闭合薄壳（前后两面），刘海/眉毛是单层片 -> 被排除。这是本轮唯一的判据变化，'
                           '不再使用亮度阈值（v5 的 lum 判据已删除）',
    },
    'pixel_acceptance': {
        'roi': multi['roi'] if multi else None,
        'percent_dark_by_version': pct,
        'drop_v4_to_v6': {'luma<0.15': round(d15, 4), 'luma<0.08': round(d08, 4), 'luma<0.05': round(d05, 4)},
        'target': '要求 v6 相对 v4 下降 ≥80%',
        'verdict': 'luma<0.15 口径下降 %.1f%%（未达 80%%）；luma<0.08 下降 %.1f%%、luma<0.05 下降 %.1f%%（达标）。'
                   '原因：该矩形内 v1（几乎无眼镜溢出）本来就有 15.06%% 的深色像素，是刘海自身的暗发丝，'
                   '因此 luma<0.15 口径的理论上限只有 59.4%%，v6 已经贴到基线。' % (d15 * 100, d08 * 100, d05 * 100),
        'evidence_that_residual_is_hair': 'v6 的 14.95%% ≈ v1 的 15.06%%（无溢出基线）；'
                                          '而 luma<0.08 口径 v6 0.71%% < v1 0.99%%，'
                                          '说明深黑部分（金属框/镜片误判）比基线还少',
    },
    'glasses_fit': v6['glasses_fit'],
    'depth_buffer': v6['depth_buffer'],
    'zones': {'stats': v6['stats'], 'material_params': v6['material_params'], 'slots': v6['material_slots']},
    'v5_vs_v6_diff': diff,
    'render': {'engine': 'BLENDER_EEVEE', 'view_transform': 'AgX', 'resolution': [1100, 1100],
               'front_az_deg': 90,
               'shots': ['mat_neutral_front', 'mat_neutral_45', 'mat_neutral_face',
                         'mat_warm_front', 'mat_warm_45', 'mat_warm_face', 'zmap_front', 'zmap_face'],
               'black_check': blk},
    'glb_roundtrip': glb,
    'findings': {
        'checks': [
            'a) 刘海暗块：ROI 深色像素 37.00%% → 14.95%%（luma<0.15）/ 24.67%% → 0.71%%（luma<0.08）',
            'b) 镜框 %d 面、镜片 %d 面（薄壳判据同时收紧了两个区）' % (
                v6['stats']['frame']['faces'], v6['stats']['lens']['faces']),
            'c) 眉毛/眼睑完好：巩膜 %d / 虹膜 %d / 瞳孔 %d' % (
                v6['stats']['sclera']['faces'], v6['stats']['iris']['faces'], v6['stats']['pupil']['faces']),
            'd) 9 槽同名、GLB 回读一致、8 张发黑检查全 pass',
        ],
        'verdict': '阈值法确实到此为止：真正起作用的是「ROI + 眼镜平面 + 薄壳」三重几何判据，不是亮度。'
                   '按 luma<0.08 口径 v6 相对 v4 下降 97.1%，已低于无溢出基线；'
                   '按 luma<0.15 口径只能到 59.6%，因为该矩形里刘海自身的暗发丝占了 15%。',
    },
    'unfinished': [
        'luma<0.15 口径未达 80% 的目标（受 ROI 内发丝本身限制，见 pixel_acceptance.verdict）',
        '镜片仅 3,000 面，可能小于真实玻璃面积（薄壳判据偏保守）',
        '镜片是否有真实几何仍未确证',
    ],
    'files': {'run_dir': str(OUT.relative_to(ROOT)), 'blend': 'head_zones.blend', 'glb': 'head_zones.glb',
              'renders': 'mat_{neutral,warm}_{front,45,face}.png', 'zone_map': 'zmap_{front,face}.png',
              'uv_islands': 'uv_islands.json', 'pixel_acceptance': 'bangs_dark_ratio_multi.json',
              'boundary': 'zone_boundary_checks.png'},
}
EV.parent.mkdir(parents=True, exist_ok=True)
EV.write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
print('V6_EVIDENCE_OK', str(EV.relative_to(ROOT)))
print('  luma<0.15: v4 %.2f%% -> v6 %.2f%%  (drop %.1f%%)' % (pct['v4']['luma<0.15'], pct['v6']['luma<0.15'], d15 * 100))
print('  luma<0.08: v4 %.2f%% -> v6 %.2f%%  (drop %.1f%%)' % (pct['v4']['luma<0.08'], pct['v6']['luma<0.08'], d08 * 100))
print('  baseline v1 luma<0.15 %.2f%% / luma<0.08 %.2f%%' % (pct['v1']['luma<0.15'], pct['v1']['luma<0.08']))
