"""R5-04 checks for the classroom lighting run (python -B)."""
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
import texture_content_report as tcr  # noqa: E402

RUN = ROOT / 'tests/acceptance/runs/v9-r5-classroom-lighting-v1'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-scene'


def stats(path):
    r = tcr.analyze_image_file(str(path))
    c = r.get('content', {})
    return {'verdict': r['verdict'], 'classification': r['classification'],
            'meanLuma': round(c.get('luma', {}).get('mean', 0), 2),
            'uniqueColors': c.get('uniqueColors'), 'sha256': r.get('input', {}).get('sha256', '')[:16]}


def mad(a, b):
    ia = np.asarray(Image.open(a).convert('RGB')).astype(np.float32)
    ib = np.asarray(Image.open(b).convert('RGB')).astype(np.float32)
    if ia.shape != ib.shape:
        return None
    return round(float(np.abs(ia - ib).mean()), 3)


def main():
    params = json.loads((EV / 'classroom-lighting-params.json').read_text(encoding='utf-8'))
    report = {'schema': 'v9_classroom_lighting_r5.v1', 'params': params, 'images': {}}
    for name in ('studio_iso', 'target_iso', 'studio_closeup', 'target_closeup'):
        report['images'][name] = stats(RUN / f'{name}.png')
    report['compare'] = {
        'studio_iso_vs_existing_iso_MAE': mad(RUN / 'studio_iso.png', ROOT / 'tests/acceptance/runs/v9-classroom-I02/iso.png'),
        'studio_vs_target_iso_MAE': mad(RUN / 'studio_iso.png', RUN / 'target_iso.png'),
        'studio_vs_target_closeup_MAE': mad(RUN / 'studio_closeup.png', RUN / 'target_closeup.png'),
    }
    report['limitations'] = [
        '没有同机位同分辨率的参考图可做逐像素对照（参考为 2720x1530 等轴测小场景图）；只能做同机位 studio vs 目标光 的自身对照。',
        '光照方向“与参考关键光一致”是人工选择（左上-前上方向）；未做自动化方向匹配。',
        '只有教室场景做了目标光；其余 5 个场景未重打光。',
        '场景材质为纯程序化颜色（0 个 TEX_IMAGE 节点），没有 UV 贴图接缝可检；接缝自动检测未做。',
    ]
    (EV / 'classroom-lighting.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('LIGHTING_CHECK_OK', json.dumps({k: v['verdict'] for k, v in report['images'].items()}),
          report['compare'])


if __name__ == '__main__':
    main()
