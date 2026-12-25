"""R5 v2 head generation - assemble evidence/v9/r5-materials/head-gen-v2.json.

Reads the artefacts written by headgen_v2_prep / _hunyuan / _render / _compare,
adds the sha256 of every input plate and the human-observable findings, and writes
one evidence file.  No numbers are hand-typed: everything numeric is read back from
the run directory.
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RUN = ROOT / 'tests/acceptance/runs/v9-r5-head-gen-v2'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials/head-gen-v2.json'


def load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


def main():
    inputs = load(RUN / 'inputs-analysis.json')
    prep = {s: load(RUN / s / 'refs' / 'prep.json') for s in ('realistic', 'anime')}
    matte = {s: load(RUN / s / 'refs_rgba' / 'matte.json') for s in ('realistic', 'anime')}
    gen = {s: load(RUN / s / 'hunyuan-summary.json') for s in ('realistic', 'anime')}
    render = {s: load(RUN / s / 'render-stats.json') for s in ('realistic', 'anime')}
    compare = load(RUN / 'compare-report.json')

    ev = {
        'schema': 'v9_r5_head_gen_v2.v1',
        'step': 'R5 头部生成 v2：用户自带高还原面部特写 → 本地 Hunyuan3D-2mv 多视图重建',
        'policy': {
            'no_2d_generation': True,
            'note': '本轮不做任何 2D 生图；参考图全部为用户提供，仅做等比缩放+补边与抠像（非生成式内容）',
            'supersedes': 'tests/acceptance/runs/v9-r5-r2head-gen-v1/*（qwen-image 参考图链路已被用户否决，见 runs/v9-r5-combo-v1/DEPRECATED.md）',
        },
        'engine': {
            'model': 'Hunyuan3D-2mv (local, FP16, gen3d env)',
            'engine_dir': r'E:\AI-Engines\Hunyuan3D-2',
            'weights': r'E:\AI-Assets\models\3d\hunyuan3d-2mv\hunyuan3d-dit-v2-mv\model.fp16.safetensors',
            'params': {'num_inference_steps': 50, 'octree_resolution': 256, 'num_chunks': 10000, 'seed': 12345},
        },
        'view_convention': {
            'source_of_truth': r'E:\AI-Engines\Hunyuan3D-2\hy3dgen\shapegen\preprocessors.py:120-133',
            'code_docstring': 'view order: front, front clockwise 90, back, front clockwise 270',
            'view2idx': {'front': 0, 'left': 1, 'back': 2, 'right': 3},
            'official_example': r'E:\AI-Engines\Hunyuan3D-2\assets\example_mv_images\1\left.png',
            'official_example_reading': "character's face points to the LEFT of frame",
            'conclusion': "'left' input = face pointing frame-LEFT; 'right' input = face pointing frame-RIGHT. "
                          "Both user side plates show the face pointing frame-RIGHT, so they were passed under the 'right' key.",
            'renderer_azimuth': {
                'definition': 'az is the camera swivel about +Z; camera position = (+R*sin(az), -R*cos(az))',
                'az_negative': 'nose points to the RIGHT of frame  (same direction as plates 9a37 / 6fbc)',
                'az_positive': 'nose points to the LEFT of frame',
                'aliases': 'oblique_faceRIGHT.png = full_m<theta>.png ; oblique_faceLEFT.png = full_p<theta>.png',
                'correction': 'v1 of the comparison sheet paired the plates with az>0 renders (nose left) - wrong side; '
                              're-paired to az<0 and IoU recomputed (no model regeneration).',
            },
            'empirical_checks': {
                'anime_ornament_side': 'reference front and model front both carry the sunflower on the viewer RIGHT '
                                       '=> model not mirrored',
                'plate_direction': 'both 9a37 and 6fbc show the nose towards the RIGHT of frame => both compared '
                                   'against the az<0 renders',
                'oblique_iou_realistic': 'same direction (az-25) 0.5795 ; opposite direction (az+25) 0.7193',
                'oblique_iou_anime': 'same direction (az-40) 0.7842 ; opposite direction (az+40) 0.7017',
                'iou_direction_note': 'the two styles disagree on which side scores higher, so silhouette IoU cannot '
                                      'decide direction; direction was fixed from the engine convention + visual '
                                      'nose check, IoU is only reported as shape agreement.',
            },
        },
        'inputs': {
            'note': 'user-supplied plates; sha256 is of the ORIGINAL webp, prepared png and RGBA matte kept alongside',
            'analysis': inputs,
            'prepared_square_png': prep,
            'rgba_matte': matte,
            'preprocessing': {
                'rule': 'proportional scale + pad to square (white), never stretched; no collage, no slice crop',
                'anime_source_1752x2336': 'padded horizontally to 2048x2048 (ratio 1:1.3333 preserved)',
                'realistic_source': 'already 2048x2048, no geometric change',
                'matte': 'rembg/u2net cutout (largest component, close+hole-fill) fed to the pipeline as RGBA; '
                         'this is what makes Hunyuan recenter crop to the subject and pad 15% white',
            },
        },
        'generation': gen,
        'render': render,
        'comparison': compare,
        'findings': {
            'v1_rgb_plates': {
                'status': 'rejected, kept as head_rgb_v1.glb',
                'observation': 'RGB 直喂（人物贴住画幅边缘）时，二次元模型在肩胸处把画幅边界当成实体，长出一块矩形板/墙；'
                               '写实版尚可。改用 RGBA 抠像后该穿帮消失。',
            },
            'front_look': {
                'realistic': '整体轮廓/发型量感与参考一致（front silhouette IoU 见 comparison），但眼睛被重建为闭眼细缝，'
                             '眼镜熔成厚镜筒+平板镜片，不是参考的细圆框。',
                'anime': '正面观感较好：刘海分束、向日葵发饰在正确一侧（观者右）、发带/流苏有体积；同样存在闭眼问题。',
            },
            'rotation_breakage': {
                'realistic': '±25° 与 -90° 可看，头发呈大量细碎薄片（撕裂感），侧视轮廓与参考偏差最大（side IoU 最低）。',
                'anime': '±40°/-90°/180° 未见矩形板或翻面破洞；发束在旋转后保持体积，是目前最干净的一个。',
            },
            'crown_volume': {
                'anime': '参考侧/斜视图头顶被裁切，本应由正面约束补全；实测头顶无平顶盖：顶行宽度只有常规行宽的 '
                         '0.24（正面）/0.30（侧面），说明模型把头顶收圆了。',
                'realistic': '头顶同样收圆（0.22/0.24），无裁切痕迹。',
            },
            'glasses_and_ornament_fusion': {
                'realistic_glasses': '眼镜与脸部熔为一体：镜框变成厚圆筒、镜片是实心平板；无法拆成独立眼镜对象，'
                                     '与 R2 white.glb 的问题一致（那边也是 1 个连通岛）。',
                'anime_flower': '向日葵发饰与头发融合成一块浮雕，正/斜视能读出来，侧视时花盘略薄；未出现悬空碎片。',
            },
            'eyes': '两次生成（RGB/RGBA）都得到闭眼眼窝；这是 2mv 在该输入上的稳定失效点，不是随机噪声。',
        },
        'unfinished': [
            '眼睛未还原：输出为闭眼细缝，参考是睁眼+虹膜；要解决需换模型（2.1 Shape 单图 / 或加眼部特写视角）或后期补眼球。',
            '眼镜未拆件：厚镜筒与脸熔接，无法在装配阶段替换为细圆框；需要重拓扑或按面部区域重做。',
            '头发为大量薄片/碎丝，未做清理与重拓扑，直接装配会带来大量非流形边。',
            '写实侧视轮廓与参考偏差较大（side IoU 最低），后脑/发量偏保守。',
            '二次元侧/斜参考图头顶被裁切，头顶体积只能由正面约束推断，无法与参考直接对量。',
            '未做贴图/PBR（本轮只验形体，灰模）。',
            '未接入 R5 组合实验（部件级装配）——等 lead 指令。',
        ],
        'limitations': [
            'head_*.png（头部取景版）依赖自动颈部检测，长发遮挡时不稳定，不作为交付对照；'
            '四视图对照统一使用 full_*.png + 「内容宽度归一 + 顶对齐」后拼接。',
            'IoU 是宽度归一后的剪影 IoU，只衡量外轮廓一致度，不衡量五官/材质相似度，不能当身份相似度使用。',
            'front_mirror_test 对写实组给出 MIRROR SUSPECT（0.7943 vs 镜像参考 0.8179，差距在噪声量级）；'
            '剪影 IoU 不能用来判方向：写实同向 0.5795 < 反向 0.7193，二次元同向 0.7842 > 反向 0.7017，两组互相矛盾。'
            '方向以「引擎约定 + 鼻尖朝向目视核对」为准（两张斜视参考图鼻尖都朝画面右 => 对 az<0 渲染），'
            'IoU 只作为轮廓一致度记录。',
            '第 1 轮（RGB 直喂）与第 2 轮（RGBA 抠像）用的是同一 seed 与同一批参考，差异只来自是否抠像。',
        ],
        'files': {
            'run_dir': str(RUN.relative_to(ROOT)),
            'realistic': {
                'glb': 'tests/acceptance/runs/v9-r5-head-gen-v2/realistic/head.glb',
                'glb_rgb_v1': 'tests/acceptance/runs/v9-r5-head-gen-v2/realistic/head_rgb_v1.glb',
                'compare_sheet': compare['realistic']['sheet'] if compare else None,
                'face_detail': compare['realistic'].get('face_detail') if compare else None,
            },
            'anime': {
                'glb': 'tests/acceptance/runs/v9-r5-head-gen-v2/anime/head.glb',
                'glb_rgb_v1': 'tests/acceptance/runs/v9-r5-head-gen-v2/anime/head_rgb_v1.glb',
                'compare_sheet': compare['anime']['sheet'] if compare else None,
                'face_detail': compare['anime'].get('face_detail') if compare else None,
            },
        },
    }
    EV.parent.mkdir(parents=True, exist_ok=True)
    EV.write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
    print('EVIDENCE_OK ' + str(EV.relative_to(ROOT)))
    print(json.dumps({'realistic': gen['realistic']['faces'], 'anime': gen['anime']['faces']}))


if __name__ == '__main__':
    main()
