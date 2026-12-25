"""R5-02 body: evidence JSON for the clothing zones."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-body-zones-v1'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials/body-material-zones.json'


def load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


b = load(OUT / 'body_zones.json')
blk = load(OUT / 'black_check.json')
glb = load(OUT / 'glb_roundtrip.json')

ev = {
    'schema': 'v9_r5_body_material_zones.v1',
    'step': 'R5-02 衣服三类（针织/牛仔/皮革）：R3 textured body 分区 + 每区材质',
    'policy': {'no_2d_generation': True},
    'source_decision': {
        'chosen': 'tests/acceptance/evidence/v9/bodies/r3/realistic-paint/textured.glb',
        'why': '单网格 40,000 面、单张 2048² baked diffuse、UV 完整（UVMap），'
               '衣服/腰带/靴子都在同一张图里，正好适合按贴图色 + 高度分区；'
               '程序化 body 没有贴图，颜色分割无从下手，只适合当几何占位',
        'asset_facts': {'faces': b['faces'], 'objects': len(b['objects']),
                        'materials_in_source': 'glTF 单材质 + 单张贴图（导入后只有一个 Image_0 2048²）',
                        'bbox': b['bbox']},
    },
    'zoning': {
        'method': [
            '逐面 UV 质心采样 2048² diffuse（sRGB→linear）得到 base colour / luminance / saturation / warm( R-B ) / blue',
            '高度先验（按该资产实测的服装分层）：靴子 z<0.10、裤袜 0.10–0.30、短裙 0.30–0.47、'
            '上衣 0.47–0.80、颈/脸 0.80–0.92、头发 >0.92（zn = (z-zmin)/height）',
            '规则优先级：金属贴图(>0.5) → 金色扣(颜色) → 头发(顶部) → 皮肤(暖色、低蓝、中亮度) → 靴子(底部) → 裙(牛仔带) → 其余针织',
            '腰带：上衣下沿的亮中性带 (zn 0.455–0.485, lum>0.45, sat<0.22) 归皮革',
        ],
        'stats': b['stats'],
        'params': b['params'],
    },
    'checks': {'black_check': blk, 'glb_roundtrip': glb,
               'shots': ['mat_neutral_front', 'mat_neutral_45', 'mat_neutral_side',
                         'mat_warm_front', 'mat_warm_45', 'mat_warm_side']},
    'findings': {
        'separable': [
            '针织（开衫+衬衫）%d 面 / %.1f%%：上衣区按高度切开后颜色一致，材质 rough 0.78 + sheen 0.25 后'
            '和皮革/牛仔的区分在渲染里明显' % (b['stats']['knit']['faces'], b['stats']['knit']['face_ratio'] * 100),
            '牛仔（短裙）%d 面 / %.1f%%：高度带 0.30–0.47 + 暗蓝灰，边界干净' % (
                b['stats']['denim']['faces'], b['stats']['denim']['face_ratio'] * 100),
            '皮革（靴子+腰带）%d 面 / %.1f%%：靴子靠高度带、腰带靠亮度带，位置正确' % (
                b['stats']['leather']['faces'], b['stats']['leather']['face_ratio'] * 100),
        ],
        'least_reliable': [
            '皮肤只有 %d 面 / %.1f%%：手臂与脸在贴图里被阴影和头发压得很暗，暖色判据只抓到最亮的部分，'
            '手背/下颌大概率留在针织区里' % (b['stats']['skin']['faces'], b['stats']['skin']['face_ratio'] * 100),
            '金属 %d 面：该资产没有 metallic 贴图（导入后只有一张 2048² diffuse），'
            '金色扣判据也没命中（腰带扣是白色不是金色）——金属区实际上不存在，'
            'GLB 回读因此只有 5 个槽（空槽不会导出）' % b['stats']['metal']['faces'],
            '裤袜（0.10–0.30）被并入针织：它其实是薄织物，但如果要单独一类需要再加高度带',
        ],
        'verdict': '三类可区分（针织 69.4% / 牛仔 13.6% / 皮革 10.3%，边界由高度带确定），'
                   '最不可靠是皮肤（1.3%，暗部漏判）与金属（0 面，缺 metallic 贴图）。',
    },
    'unfinished': [
        '皮肤区召回低（手臂/脸暗部），需要加亮度补偿或用手部多边形手动补',
        '金属类无源数据（无 metallic 贴图），扣件只能靠颜色且本例是白色',
        '裤袜未单列，混在针织里',
        '未做 UV 岛一致性约束（该资产 UV 是单张烘焙图，岛很多）',
    ],
    'files': {'run_dir': str(OUT.relative_to(ROOT)), 'blend': 'body_zones.blend', 'glb': 'body_zones.glb',
              'zone_map': ['zmap_front.png', 'zmap_side.png'],
              'renders': 'mat_{neutral,warm}_{front,45,side}.png',
              'boundary': 'zone_boundary_checks.png', 'metrics': 'body_zones.json'},
}
EV.parent.mkdir(parents=True, exist_ok=True)
EV.write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
print('BODY_EVIDENCE_OK', str(EV.relative_to(ROOT)))
for k, v in b['stats'].items():
    print('  %-8s %6d faces  %.2f%%' % (k, v['faces'], v['face_ratio'] * 100))
