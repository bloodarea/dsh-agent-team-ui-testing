"""R5-03 v2: evidence JSON."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v2'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials/anime-npr-v2.json'


def load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


b = load(OUT / 'anime_npr_v2_build.json')
pal = load(OUT / 'palette.json')
blk = load(OUT / 'black_check.json')

ev = {
    'schema': 'v9_r5_anime_npr_v2.v1',
    'step': 'R5-03 v2 二次元 NPR：有贴图资产（anime-paint body）分区 + 三阶 toon + 反壳描边',
    'policy': {'no_2d_generation': True, 'pbr_skin_used': False},
    'asset_check': {
        'source': b['source'],
        'uv_layers': 1, 'texture': '2048 x 2048 (Image_0)', 'material_slots': 1,
        'faces': b['faces'], 'bbox': b['asset']['bbox'],
        'note': '与上一版无 UV/无贴图的混元头不同，本资产有 UV + 2048² 贴图，分区可以按颜色做。',
    },
    'zoning': {
        'rules': [
            '阈值在 sRGB 空间判定（线性空间直接套会全部判错，见 unfinished）',
            'boots = 亮度<0.24 且 zn<0.13',
            'hair = R>0.42 且 R>1.7B 且 G>1.15B 且 sat>0.35（橙色，全身判据，不限高度）',
            'skin = 0.45<亮度<0.92 且 sat<0.32 且 R>B（排除白/橙）',
            'flower = 金色族 R>0.55 G>0.40 B<0.35 sat>0.40',
            'ribbon = 亮度<0.24 且 zn>=0.13（黑胸衣/缎带/裙摆黑片）',
            'dress = 白/浅灰 + 其余未命中',
            'eye = 脸部两个椭圆（|x|=0.055, zn≈0.885, 半径 0.030×0.014）',
        ],
        'stats': b['stats'],
    },
    'npr': {
        'graph': 'Diffuse -> ShaderToRGB -> ColorRamp(CONSTANT 3 档) -> Emission(0.9)',
        'bands': b['bands'], 'tints': b['tints'], 'base_colours': b['base_colours'],
        'eye_highlight': '两枚 radius 0.012 的白色自发光球，位置 %s（确定性几何）' % b['eye_dots'],
        'hair_highlight': 'hair 的 tint 高档 1.06 形成方向性亮带',
        'cloth_folds': 'dress 保留 0.70/0.88/1.00 三档，褶皱由 Diffuse 明暗进入 ramp',
    },
    'outline': b['outline'],
    'renders': {'shots': ['npr_{outline,nooutline}_{front,45,side,face}.png'],
                'resolution': [1080, 1080], 'black_check': blk},
    'palette': {
        'meanNearestDistanceRGB': pal['meanNearestDistanceRGB'],
        'meanHueDiffDeg': pal['meanHueDiffDeg'],
        'per_zone': pal['per_zone'],
        'ref_palette': pal['ref_palette'],
        'note': '整体为渲染像素 k=6 与参考 k=6 的最近距离；逐区是本区 baseColor 与参考色板最近簇的距离',
    },
    'findings': {
        'works': [
            '分区可做且量级合理：hair %d (%.1f%%)、ribbon %d (%.1f%%)、dress %d (%.1f%%)、'
            'skin %d (%.1f%%)、boots %d、eye %d' % (
                b['stats']['hair']['faces'], b['stats']['hair']['face_ratio'] * 100,
                b['stats']['ribbon']['faces'], b['stats']['ribbon']['face_ratio'] * 100,
                b['stats']['dress']['faces'], b['stats']['dress']['face_ratio'] * 100,
                b['stats']['skin']['faces'], b['stats']['skin']['face_ratio'] * 100,
                b['stats']['boots']['faces'], b['stats']['eye']['faces']),
            '三阶 toon + 反壳描边（厚度 %s 世界单位 = 1080p 2 px）+ 眼区高光球全部成立' % b['outline']['thickness_world'],
            '8 张渲染发黑检查全 pass',
            '色板：整体 meanNearestDistanceRGB **%s** / meanHueDiff **%s°**；逐区最好 dress %s、skin %s，最差 flower %s' % (
                pal['meanNearestDistanceRGB'], pal['meanHueDiffDeg'],
                pal['per_zone']['dress']['distance_rgb'], pal['per_zone']['skin']['distance_rgb'],
                pal['per_zone']['flower']['distance_rgb']),
        ],
        'fails': [
            'flower 只有 %d 面：向日葵在这张 2048² 贴图里和橙发/橙缎带同色，颜色阈值分不开' % b['stats']['flower']['faces'],
            '脸部偏白：脸部大面积落在 dress（高亮低饱和）而不是 skin，脸的肤色没分出来',
            'eye 区只有 %d 面，虹膜/瞳孔没有分层，靠两枚自发光球假装高光' % b['stats']['eye']['faces'],
            '模型自带一块悬浮黑色碎件（左侧），属于资产本身，未清理',
        ],
        'verdict': '有贴图的资产上分区基本成立（发/黑饰/裙/靴可分开，色板距离 25–55），'
                   '但花饰（向日葵）与脸部肤色两块不可靠：前者与橙发同色、后者被白裙阈值吞掉。',
    },
    'unfinished': [
        '向日葵/橙缎带需要形状或位置先验（颜色不可分）',
        '脸部肤色需要单独的脸部区域掩码，而不是全局亮度/饱和度阈值',
        '眼区虹膜/瞳孔分层未做',
        '悬浮碎件未清理',
    ],
    'files': {'run_dir': str(OUT.relative_to(ROOT)), 'blend': 'anime_npr_v2.blend',
              'palette': 'palette.json', 'build': 'anime_npr_v2_build.json',
              'renders': 'npr_{outline,nooutline}_{front,45,side,face}.png'},
}
EV.parent.mkdir(parents=True, exist_ok=True)
EV.write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
print('V2_EVIDENCE_OK', str(EV.relative_to(ROOT)))
print('  palette overall d=%.2f hue=%.2f' % (pal['meanNearestDistanceRGB'], pal['meanHueDiffDeg']))
