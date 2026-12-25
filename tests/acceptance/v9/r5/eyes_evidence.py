"""R5 eyes experiment - assemble evidence/v9/r5-materials/eyes-rebuild.json."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
EY = ROOT / 'tests/acceptance/runs/v9-r5-eyes-v1'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials/eyes-rebuild.json'


def load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


ev = {
    'schema': 'v9_r5_eyes_rebuild.v1',
    'step': 'R5 眼部局部重建实验（不重跑整头、不做 2D 生图）',
    'policy': {
        'no_2d_generation': True,
        'note': '全部输入为已有 3D 头部 glb + 用户参考图；只做几何重建与颜色常量，未生成任何 2D 图',
    },
    'diagnostics': {
        'question': '灰模的“闭眼”到底是空洞、凹槽，还是凸面/平坦眼睑？',
        'method': '正视前表面深度图（min-y 网格 200x140）+ 多条 z 行的水平剖面 + 近距特写 + 线框',
        'per_style': {s: load(EY / s / 'probe.json') for s in ('realistic', 'anime')},
        'finding': (
            '两种风格的眼下表面都是**浅而平滑的眼睑脊**：水平剖面在整个眼区只有 2-3 cm 级的缓慢起伏，'
            '既没有真正的眼窝空洞（没有负向凹陷/背face），也没有独立眼球凸面。'
            '自动对称极值检测（bump×镜像）在写实组给出 z≈0.69 的伪峰（刘海碎发），在二次元组给出 z≈0.32 的低行伪峰，'
            '都被随后的渲染核对推翻 —— 说明“靠几何显著性找眼睛”在这两个网格上不可靠。'
        ),
        'consequence': '眼位改为「参考图量测比例 + 渲染核对迭代」确定，并把该不确定性写进 limitations。',
    },
    'anchors': {
        'method': 'plate measurement (eyes_refmeasure.py) + 1 round of render-check correction',
        'plate_measurement': load(EY / 'refmeasure.json'),
        'final': {
            'realistic': {'ipd': 0.50, 'z_eye': 0.03, 'eye_r': 0.085, 'lens_r': 0.135},
            'anime': {'ipd': 0.51, 'z_eye': 0.00, 'eye_r': 0.115, 'lens_r': 0.13},
        },
        'correction_history': (
            'v1 用 z_eye=0.62（按鼻尖+解剖比例估）→ 渲染发现整副眼镜被装到额头上；'
            'v2 按渲染图反推实际眼线 z≈0.03（写实）/0.00（二次元）并扩大 IPD 到 0.50/0.51，位置才落对。'
        ),
    },
    'built': {s: load(EY / s / 'build.json') for s in ('realistic', 'anime')},
    'colours': {
        'plate_iris_rgb_sampled': load(EY / 'plate_iris_rgb.json'),
        'constants_used': {'iris_anime': [0.62, 0.26, 0.05], 'iris_real': [0.30, 0.16, 0.07],
                           'sclera': [0.90, 0.88, 0.86], 'pupil': [0.02, 0.015, 0.012]},
        'honesty': '虹膜/眼白颜色是手填常量（线性空间近似），不是从参考图自动取色；采样值见上，'
                   '写实 (85,57,43)、二次元 (128,69,34)，二次元常量偏亮偏橙。',
    },
    'outputs': {
        'sheets': {s: str((EY / s / f'eyes_compare_{s}.png').relative_to(ROOT)) for s in ('realistic', 'anime')},
        'per_style': {s: {'blend': str((EY / s / 'head_eyes.blend').relative_to(ROOT)),
                          'views': load(EY / s / 'render.json')} for s in ('realistic', 'anime')},
    },
    'findings': {
        'realistic': (
            '眼位/瞳距/镜框对上了：细圆框（torus 镜圈 + 鼻梁 + 镜腿）+ 独立眼球/虹膜/瞳孔/高光已生成，'
            '正面看已经是“戴细圆框眼镜的眼睛”。但熔接的厚镜框只能按环形删面，'
            '删除 12,770 面后在镜圈内外留下碎面和一圈开口边界（灰模里能看到齿状残片），'
            '所以“去掉旧镜框”这一步只算部分成立，需要 boolean 或局部重拓扑。'
        ),
        'anime': (
            '眼白/虹膜/瞳孔/高光/睫毛点都放在了正确位置，正面与 -40° 斜视都能读出眼形与朝向；'
            '但眼白球体是“贴在”眼睑外面（没有开眼窝），斜视时明显外凸；睫毛是一串小珠，不是发丝。'
        ),
    },
    'unfinished': [
        '写实组旧厚镜框没有干净清除：环形删面留下齿状残片 + 开口边界，需要 boolean/重拓扑。',
        '写实组没有真正的眼睑开口几何：眼球是贴在浅眼睑脊上的球，近看像“贴眼睛”，未做上下眼睑与褶皱。',
        '二次元组眼白外凸、未做眼窝，睫毛是珠串；未使用 41f2 的眼部裁剪做纹理（只用了平色）。',
        '虹膜颜色是手填常量，二次元偏亮偏橙（采样值 128,69,34 已记录）。',
        '眼位/尺度靠“渲染核对”迭代确定，不是可靠的特征检测；同一流程换模型需要重新标定。',
    ],
    'limits': [
        '本轮只在两个已生成头上做局部实验，没有回写 head-gen-v2 的 glb，也没有重跑整头。',
        '对照图沿用 head-gen-v2 的归一化规则（内容宽度归一+顶对齐），不是像素级对准，不能当相似度评分。',
    ],
}
EV.parent.mkdir(parents=True, exist_ok=True)
EV.write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
print('EYES_EVIDENCE_OK', str(EV.relative_to(ROOT)), len(json.dumps(ev)))
