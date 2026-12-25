"""R5 target inspection - assemble evidence/v9/r5-materials/tripo-inspect.json."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-tripo-inspect-v1'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials/tripo-inspect.json'


def load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


structure = load(OUT / 'structure.json')
rig = load(OUT / 'render_rig.json')
probe = load(OUT / 'probe_rig.json')
anchors = load(OUT / 'eye_anchors.json')

m = structure['meshes'][0]
ev = {
    'schema': 'v9_r5_tripo_inspect.v1',
    'step': 'R5 靶机鉴定：Tripo 头部底模（只鉴定，不做材质）',
    'policy': {'no_2d_generation': True,
               'note': '所有输入为已有 .blend/.glb 与用户参考图；本轮只做统计、渲染与对照，未生成任何 2D 图'},
    'asset': {
        'blend': 'tests/acceptance/evidence/v9/tripo-input/tripo_head.blend',
        'glb': 'tests/acceptance/evidence/v9/tripo-input/tripo_head_meshopt.glb',
        'source_note': '用户在网页 Tripo 预览中生成并缓存',
    },
    'structure': {
        'objects': structure['scene']['objects_total'],
        'object_names': [o['name'] for o in structure['scene']['objects']],
        'mesh_objects': structure['scene']['mesh_objects'],
        'cameras_in_file': structure['scene']['cameras'],
        'lights_in_file': structure['scene']['lights'],
        'verts': m['verts'], 'tris': m['polys'],
        'uv_layers': m['uv_layers'],
        'material_slots': m['material_slots'],
        'materials_in_file': structure['materials'],
        'images': structure['images'],
        'texture_note': '实测：1 张 8192² Color(sRGB,packed) + NormalGL 4096² + ORM 4096²（Non-Color），'
                        '不是 3 张 8192²。Color 展开约 1024 MiB 显存/内存。',
        'smooth': {'smooth_faces': m['smooth_faces'], 'flat_faces': m['shade_flat_faces'],
                   'smooth_ratio': m['smooth_ratio'], 'has_custom_normals': m['has_custom_normals']},
        'bbox_world': m['bbox_world'], 'size_xyz': m['size'],
        'islands': structure['islands']['count'],
        'island_note': 'loose parts 拆分后只有 1 个连通域：眼睛、眼镜、头发、脸是同一张连续网格，没有独立可替换对象',
        'scale': structure['scale'],
    },
    'render': {
        'engine': rig['engine'], 'view_transform': rig['view_transform'], 'film_transparent': rig['film_transparent'],
        'resolution': rig['resolution'], 'ortho_scale_full_body': rig['ortho_scale'],
        'lights': rig['lights'], 'front_az_deg': rig.get('front_az'),
        'views_deg': {'front': 90, 'p45': 135, 'm45': 45, 'm25': 65, 'side': 0, 'back': 270,
                      'note': 'az=-90/+90 与 +45/-45 的语义：az<0 一侧鼻尖朝画面右；side=0 与 m25 同侧'},
        'face_closeup': rig.get('face_closeup'),
        'eye_anchors': anchors,
        'shots': rig.get('shots'),
    },
    'comparison': load(OUT / 'compare.json'),
    'findings': {
        'eyes': {
            'strength': '有真正的眼窝/眼睑几何（灰模下能看出上下眼睑与眼球位置），虹膜/瞳孔/睫毛画在 8K 贴图里；'
                        '比 R2（灰模眼区是平滑低模眼窝）和 Hunyuan（闭眼细缝、无眼球）都更完整。',
            'weakness': '眼球不是独立几何，虹膜/高光全靠贴图；换个光照或近景放大就露出“画上去”的平感；'
                        '眼位由贴图决定，几何上无法单独替换眼球。',
        },
        'glasses': {
            'strength': '细圆框是**真实几何**：独立镜圈（细环）、鼻梁、镜腿都有，形状与参考的细圆框一致；'
                        'R2 的镜框也是细的但网格粗糙，Hunyuan 的是熔成厚镜筒+平板镜片。',
            'weakness': '镜框与脸熔在同一张连续网格上（1 个连通域），不能像部件那样单独换材质/替换；'
                        '近景看镜圈截面略扁、镜腿与头侧连接处粘连。',
        },
        'hair': {
            'strength': '发束量感与走向最接近参考：发际、刘海分束、白色挑染位置都对；表面比 Hunyuan 的碎丝干净得多。',
            'weakness': '发丝是"光滑发壳 + 8K 画出来的发丝"，灰模下几乎没有发丝几何（只有轮廓边缘的少量片状）；'
                        'R2 的发梢有一批独立碎发片，Hunyuan 是大量撕裂薄片——三者里 Tripo 最干净但最"贴图化"。',
        },
        'textures': {
            'strength': '三家里唯一带 PBR 贴图的：8192² Color + 4096² NormalGL + 4096² ORM，'
                        '近景皮肤/发丝/镜框细节都靠它，R2 与 Hunyuan 都是纯灰模。',
            'weakness': 'Normal/ORM 只有 4096²，是 Color 的一半；发丝与皮肤细节在高倍特写下会糊；'
                        '单材质单 UV，眼镜/眼球/头发共用一张图，无法按部件单独调参。',
        },
        'overall': '作为"靶机"（对照基准）比 R2 头和 Hunyuan 头都强一个档：结构完整、眼镜是真几何、有 8K 贴图；'
                   '短板是"一切都是同一张连续网格 + 贴图驱动"，部件级替换与真实发丝几何仍需后处理。',
    },
    'unfinished': [
        '未做材质/贴图重制（本轮只鉴定，按要求不动材质）。',
        '未做拓扑检查（非流形、退化面、法线一致性未统计）——4.78M 三角面全量分析未跑。',
        '眼球/眼镜/发束无法按对象拆分（单连通），若后续要做部件级替换需先做区域分割或重拓扑。',
        '眼位是"渲染-标定"两轮得到的近似值（IPD 0.19、眼线 z=0.07），首次自动检测锁到了眉毛/镜框上沿；'
        'face_closeup 用 1.9×IPD 构图，已排除头顶但未与参考做像素级对齐。',
        'obligue 参考是 20-30°，对照用的是 25° 渲染（同向 az<0 一侧）；未做像素级套准。',
    ],
    'limits': [
        '对照图沿用"内容宽度归一 + 顶对齐"，只用于形状/结构目视比对，不是相似度评分。',
        '8K 贴图在 EEVEE 下按 mipmap 采样，特写里的发丝锐度可能低于原始贴图分辨率。',
    ],
    'files': {
        'run_dir': str(OUT.relative_to(ROOT)),
        'structure': 'structure.json', 'rig': 'render_rig.json', 'probe_rig': 'probe_rig.json',
        'renders_textured': [f'tex_{v}.png' for v in ('front', 'p45', 'm45', 'm25', 'side', 'back', 'face_closeup')],
        'renders_clay': [f'clay_{v}.png' for v in ('front', 'p45', 'm45', 'm25', 'side', 'back', 'face_closeup')],
        'compare': ['compare_views.png', 'compare_face.png'],
    },
}
EV.parent.mkdir(parents=True, exist_ok=True)
EV.write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
print('TRIPO_EVIDENCE_OK', str(EV.relative_to(ROOT)), len(json.dumps(ev)))
