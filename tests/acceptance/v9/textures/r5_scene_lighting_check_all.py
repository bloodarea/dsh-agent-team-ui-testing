"""R5-04 checks for the six-scene lighting run (python -B)."""
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
import texture_content_report as tcr  # noqa: E402

RUN = ROOT / 'tests/acceptance/runs/v9-r5-scene-lighting-v1'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-scene'
BASE_RUNS = {
    'dorm-interior': 'v9-dorm-interior-I01',
    'dorm-building': 'v9-dorm-building-I01',
    'classroom': 'v9-classroom-I02',
    'canteen': 'v9-canteen-I01',
    'sports-field': 'v9-sports-field-I01',
    'teaching-building': 'v9-teaching-building-I01',
}


def stats(path):
    r = tcr.analyze_image_file(str(path))
    c = r.get('content', {})
    return {'verdict': r['verdict'], 'classification': r['classification'],
            'meanLuma': round(c.get('luma', {}).get('mean', 0), 2),
            'uniqueColors': c.get('uniqueColors'),
            'sha256': r.get('input', {}).get('sha256', '')}


def mad(a, b):
    ia = np.asarray(Image.open(a).convert('RGB')).astype(np.float32)
    ib = np.asarray(Image.open(b).convert('RGB')).astype(np.float32)
    if ia.shape != ib.shape:
        return None
    return round(float(np.abs(ia - ib).mean()), 3)


def main():
    params = json.loads((EV / 'scene-lighting-params.json').read_text(encoding='utf-8'))
    report = {'schema': 'v9_scene_lighting_r5.v1', 'blender': None, 'scenes': {}}
    for name in BASE_RUNS:
        d = RUN / name
        rec = {'params': params['scenes'][name], 'images': {}, 'compare': {}}
        for img in ('studio_iso', 'target_iso', 'studio_closeup', 'target_closeup'):
            rec['images'][img] = stats(d / f'{img}.png')
        rec['compare']['studio_iso_vs_existing_iso_MAE'] = mad(
            d / 'studio_iso.png', ROOT / 'tests/acceptance/runs' / BASE_RUNS[name] / 'iso.png')
        rec['compare']['studio_iso_vs_existing_closeup_MAE'] = mad(
            d / 'studio_closeup.png', ROOT / 'tests/acceptance/runs' / BASE_RUNS[name] / 'closeup.png')
        rec['compare']['studio_vs_target_iso_MAE'] = mad(d / 'studio_iso.png', d / 'target_iso.png')
        rec['compare']['studio_vs_target_closeup_MAE'] = mad(d / 'studio_closeup.png', d / 'target_closeup.png')
        report['scenes'][name] = rec

    report['limitations'] = [
        '没有同机位同分辨率的参考图可做逐像素对照（参考为 2720x1530 等轴测小场景图）；只能做同机位 studio vs 目标光 的自身对照。',
        '光照方向“与参考关键光一致”是人工选择（左上-前上方向）；未做自动化方向匹配。',
        '场景材质为纯程序化颜色（0 TEX_IMAGE 节点），无 UV 贴图接缝可检；接缝自动检测未做。',
        'studio 基线沿用各 candidate.blend 自带的三灯 studio 棚（与 v9-classroom-I02 相同配方）；iso/closeup 机位沿用 build_character.render_set 的 classroom_views。',
    ]
    (EV / 'scene-lighting.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

    # supersede pointer on the earlier classroom-only report
    old = EV / 'classroom-lighting.json'
    if old.exists():
        d = json.loads(old.read_text(encoding='utf-8'))
        d['supersededBy'] = 'scene-lighting.json (6 scenes)'
        old.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding='utf-8')

    summary = {k: {'iso': v['images']['studio_iso']['verdict'], 'target': v['images']['target_iso']['verdict'],
                   'std_existing_MAE': v['compare']['studio_iso_vs_existing_iso_MAE'],
                   's_vs_t_iso': v['compare']['studio_vs_target_iso_MAE']}
               for k, v in report['scenes'].items()}
    print('SCENE_LIGHTING_CHECK_OK', json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
