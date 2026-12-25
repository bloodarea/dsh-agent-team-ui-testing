"""R5-02 head: comparison sheet (neutral vs warm) + evidence JSON."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v1'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials/head-material-zones.json'
FONT = 'C:/Windows/Fonts/arial.ttf'


def load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


def sheet():
    cols = [('front', 'mat_neutral_front.png', 'mat_warm_front.png'),
            ('45 deg', 'mat_neutral_45.png', 'mat_warm_45.png'),
            ('face closeup', 'mat_neutral_face.png', 'mat_warm_face.png')]
    CELL, TOP = 520, 34
    sh = Image.new('RGB', (CELL * 3, CELL * 2 + 46), (255, 255, 255))
    d = ImageDraw.Draw(sh)
    d.text((10, 8), 'R5-02 head: neutral light (top) vs warm target key light (bottom), same camera',
           fill=(10, 10, 10), font=ImageFont.truetype(FONT, 18))
    for r, row in enumerate((0, 1)):
        for c, (label, n, w) in enumerate(cols):
            p = OUT / (n if row == 0 else w)
            if not p.exists():
                continue
            im = Image.open(p).convert('RGBA')
            bg = Image.new('RGB', im.size, (248, 248, 248))
            bg.paste(im, mask=im.split()[3])
            bg.thumbnail((CELL, CELL), Image.LANCZOS)
            sh.paste(bg, (c * CELL + (CELL - bg.width) // 2, 40 + r * CELL + TOP))
            d.text((c * CELL + 10, 40 + r * CELL + 8), ('neutral' if r == 0 else 'warm') + ': ' + label,
                   fill=(25, 25, 25), font=ImageFont.truetype(FONT, 15))
    sh.save(OUT / 'compare_neutral_vs_warm.png', 'PNG')


zones = load(OUT / 'zones_build.json')
glb = load(OUT / 'glb_roundtrip.json')
blk = load(OUT / 'black_check.json')
probe = load(OUT / 'probe.json')

ev = {
    'schema': 'v9_r5_head_material_zones.v1',
    'step': 'R5-02-head：单 UV 语义分区 + 每区独立材质（Tripo 头部底模）',
    'policy': {'no_2d_generation': True, 'no_material_rebake': True,
               'note': '保留原 8192² Color 贴图作为各分区 Base Color，只调 PBR 参数；未重烘焙、未生成任何 2D 图'},
    'base_asset': {'blend': 'tests/acceptance/evidence/v9/tripo-input/tripo_head.blend',
                   'faces': zones['faces'], 'material_slots_in_source': 1,
                   'textures': probe['images'] if probe else None},
    'zoning': {
        'method': [
            'per-face UV 质心采样 Color(8192² sRGB→linear) 与 ORM(4096²)：得到 base colour / luminance / saturation',
            '几何掩膜：镜组外壳 = 位于面部前表面之前、且落在两个镜片圆盘（眼心 ± 0.105）内的面',
            '眼区椭圆：以标定的眼线 z=0.070、IPD=0.19（沿 ±Y，脸朝 +X）为基准的圆盘（半径 0.058）',
            '嘴部椭圆：z ∈ [z_eye-0.270, z_eye-0.165]、|y| < 0.095、x > cx+0.14；唇 = 其中 R 明显高于 G/B 的面',
            '眉睫带：眼线上方 0.004–0.090、|y| ∈ (0.02, 0.14)、亮度 < 0.075 且饱和度 > 0.12',
            '头发：未被上面任一区占用，且（暗暖色 < 0.055 且 sat>0.10）或 |y|>0.30 或 z>z_eye+0.20',
            '皮肤：剩余默认区',
        ],
        'order': 'frame/lens → pupil → iris → sclera → lip → brow_lash → hair → skin',
        'anchor': zones['anchor'],
        'stats': zones['stats'],
    },
    'materials': {
        'slots': zones['material_slots'],
        'params': zones['material_params'],
        'notes': '镜片用 transmission=1.0 / IOR 1.5 / roughness 0.03；镜框 metallic 0.9 / roughness 0.25；'
                 '皮肤 roughness 0.48 + subsurface 0.12；头发 roughness 0.38 + sheen 0.35 + anisotropic 0.6；'
                 '眼睛 rough 0.05–0.08；唇 0.40。参数全部为上表数值。',
        'texture_source': 'Color_20b5c646…（8192² sRGB）→ Base Color；NormalGL 4096² 接入皮肤/头发/唇/镜框',
    },
    'render': {
        'engine': 'BLENDER_EEVEE', 'view_transform': 'AgX', 'resolution': [1100, 1100],
        'front_az_deg': 90, 'light_rig': '3-point area lights, key 460k² W / fill 230k² W / rim 300k² W，'
                                          'warm 版仅把 Key 改成 (1.0,0.80,0.60)、Fill 改成 (0.85,0.90,1.0)',
        'shots': ['mat_neutral_front', 'mat_neutral_45', 'mat_neutral_face',
                  'mat_warm_front', 'mat_warm_45', 'mat_warm_face', 'zmap_front', 'zmap_face'],
        'black_check': blk,
    },
    'glb_roundtrip': glb,
    'findings': {
        'verdict': '分区成立但只在"眼部与镜组"这一档可靠；皮肤/头发边界最不可靠。',
        'reliable': [
            '眼睛三分区（sclera 0.94% / iris 0.64% / pupil 0.21% 面占比）在 zmap 上肉眼可核对，边界落在眼睑内缘',
            '镜框(0.27%)/镜片(0.80%) 分开了，镜片区在灰模 zmap 上是连续的蓝盘',
        ],
        'unreliable': [
            '皮肤↔头发：亮色挑染（白色发束）按颜色会被判成皮肤，只能靠 z>z_eye+0.20 / |y|>0.30 的几何兜底，'
            '所以发际线处是一条硬直线而不是贴合发丝走向',
            '唇区是把整块嘴部椭圆都判成唇（规则只看 R 通道相对强度），比真实唇形大三到四倍',
            '眉睫带与发际/刘海暗部混在一起，zmap 里眉区上方有几块被误判成头发',
        ],
    },
    'unfinished': [
        '未做按 UV 岛的连通性约束：同一分区在 UV 上可能碎裂，未统计 UV 岛内一致性',
        '镜片未做真实透射遮挡测试（EEVEE 下 transmission 需要 raytracing/厚度设置，本轮只验证材质参数正确写入）',
        '分区阈值是手工标定的一版，未做逐像素 ground truth 精度评估（只有 3 处边界抽查图）',
        '8K 贴图未做色彩空间校验以外的处理；毛发/皮肤边界若要做准，需要法线/曲率辅助或手工笔刷修边界',
    ],
    'files': {'run_dir': str(OUT.relative_to(ROOT)),
              'zones_blend': 'head_zones.blend', 'glb': 'head_zones.glb',
              'zone_map': ['zmap_front.png', 'zmap_face.png'],
              'boundary_checks': 'zone_boundary_checks.png',
              'compare': 'compare_neutral_vs_warm.png'},
}
EV.parent.mkdir(parents=True, exist_ok=True)
EV.write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
print('ZONE_EVIDENCE_OK', str(EV.relative_to(ROOT)), len(json.dumps(ev)))


if __name__ == '__main__':
    sheet()
    print('SHEET_OK compare_neutral_vs_warm.png')
