"""R5-03 anime NPR: evidence JSON."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v1'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials/anime-npr.json'


def load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


b = load(OUT / 'anime_npr_build.json')
pal = load(OUT / 'palette.json')
probe = load(OUT / 'parts_probe.json')

ev = {
    'schema': 'v9_r5_anime_npr.v1',
    'step': 'R5-03 二次元 NPR：几何分区 + 三阶 toon + 反壳描边',
    'policy': {'no_2d_generation': True},
    'asset_reality_check': {
        'source': b['source'], 'faces': b['faces'],
        'uv_layers': 0, 'textures': 0, 'vertex_colours': 0, 'materials': 0,
        'loose_parts': 13,
        'note': '探针结果：head.glb 没有 UV、没有贴图、没有顶点色、没有材质；'
                '整块网格是 1 个连通域（682,354 面）+ 12 个 8–300 面的小碎片。'
                '因此「按贴图颜色分区」在本资产上不成立，只能按几何位置/法线分区。',
        'consequence': '下面的分区规则全部是几何先验，不是颜色分割；这也是本轮最大的精度上限。',
    },
    'zoning': {
        'rules': [
            'hair = 默认（未被其它区覆盖的全部）',
            'skin = 前脸椭圆：py 在模型前 62% 侧 且 (px/0.50)^2 + ((pz+0.02)/0.40)^2 < 1',
            'eye = 前脸两个椭圆（中心 |px|=0.235, pz=-0.055；半径 0.105×0.062）',
            'ornament = 模型 +X 侧下方簇 (px>0.52 & pz<-0.45) ∪ (px>0.45 & pz<-0.70)',
            'clothes = 底部 6% 高度带（该资产是头胸像，没有白裙，只有底部切面）',
        ],
        'stats': b['stats'],
        'verdict': '几何上能分出的只有 hair / skin / 底部切面 三类；'
                   'ornament 与 eye 是包围盒式近似，不精确（见 unfinished）。',
    },
    'npr': {
        'graph': 'Diffuse BSDF -> ShaderToRGB -> ColorRamp(CONSTANT, 3 stops) -> Emission',
        'bands': b['bands'], 'zone_tint': b['zone_tint'], 'base_colours': b['base_colours'],
        'eye_highlight': '未单独实现（原计划的白点高光没有落到几何上，眼区只是一块平色）',
        'hair_highlight_band': '通过 hair 的 wrap 档 (0.62/0.86/1.06) 产生方向性亮带，非独立高光',
        'cloth_folds': '衣服区保留 3 档 + 0.70/0.88/1.00 的 tint，褶皱靠 Diffuse 明暗进入 ramp',
    },
    'outline': b['outline'],
    'renders': {'shots': ['npr_outline_front', 'npr_outline_45', 'npr_outline_side', 'npr_outline_face',
                          'npr_nooutline_front', 'npr_nooutline_45', 'npr_nooutline_side', 'npr_nooutline_face'],
                'resolution': [1080, 1080], 'background': 'neutral 0.93 grey', 'view_transform': 'Standard'},
    'palette': pal,
    'findings': {
        'works': [
            '三阶 CONSTANT toon（0.60/0.82/1.00）在 EEVEE 下成立，Diffuse→ShaderToRGB→Ramp→Emission 链路可复现',
            '反壳描边成立：Solidify 厚度 %s 世界单位 = 1080p 下 2 px（ortho %s），背面剔除 + 黑 emission' % (
                b['outline']['thickness_world'], b['outline']['ortho_scale']),
            '主色板对照：meanNearestDistanceRGB **%.2f**/255、meanHueDiff **%.2f°**（k=6，去背景）' % (
                pal['meanNearestDistanceRGB'], pal['meanHueDiffDeg']),
        ],
        'fails': [
            '几何分区不可靠：ornament 区是一个包围盒，把 +X 侧下方的头发也吞了进去（渲染里右侧大片黄色）',
            '眼区只有 %d 面（0.3%%），没有虹膜/瞳孔分层，渲成一块白斑；白点高光未实现' % b['stats']['eye']['faces'],
            'clothes 区只是底部切面带（%d 面），该资产没有白裙可分区' % b['stats']['clothes']['faces'],
            '没有贴图/UV ⇒ 无法做「逐区域主色差」的真对照，只能给整体色板距离',
        ],
        'verdict': 'NPR 管线（三阶 toon + 反壳描边 + 色板量化）跑通了，但**分区不成立**：'
                   '该资产无 UV/贴图/顶点色，几何先验只能分出头发与脸，花饰与眼睛都是包围盒近似。',
    },
    'unfinished': [
        '分区需要真源数据（重做 UV + 烘焙 ID map，或换带贴图的资产）',
        '眼区虹膜/瞳孔/高光未实现',
        '花饰区按包围盒，未做形状/连通性筛选',
        '衣服区（白裙）在该资产不存在',
        '逐区域主色差未做（缺可靠分区）',
    ],
    'files': {'run_dir': str(OUT.relative_to(ROOT)), 'blend': 'anime_npr.blend',
              'palette': 'palette.json', 'build': 'anime_npr_build.json',
              'renders': 'npr_{outline,nooutline}_{front,45,side,face}.png'},
}
EV.parent.mkdir(parents=True, exist_ok=True)
EV.write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
print('ANIME_EVIDENCE_OK', str(EV.relative_to(ROOT)))
print('  palette: meanNearestDistanceRGB %.2f / meanHueDiff %.2f deg' % (
    pal['meanNearestDistanceRGB'], pal['meanHueDiffDeg']))
print('  zones:', {k: v['faces'] for k, v in b['stats'].items()})
