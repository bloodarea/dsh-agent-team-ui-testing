"""R5-01 consolidation for the six campus scenes (python -B).

- material channel: from the bpy dump (no TEX_IMAGE nodes -> not applicable, recorded)
- image channel: analyze every existing scene render (iso/top/low/closeup)
- negative: 1x1 transparent + 1x1 black PNG must FAIL the content check
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
import texture_content_report as tcr  # noqa: E402
from PIL import Image  # noqa: E402

OUT = ROOT / 'tests/acceptance/evidence/v9/r5-scene'
RUNS = ROOT / 'tests/acceptance/runs'
SCENES = {
    'dorm-interior': 'v9-dorm-interior-I01',
    'dorm-building': 'v9-dorm-building-I01',
    'classroom': 'v9-classroom-I02',
    'canteen': 'v9-canteen-I01',
    'sports-field': 'v9-sports-field-I01',
    'teaching-building': 'v9-teaching-building-I01',
}
VIEWS = ('iso', 'top', 'low', 'closeup')


def write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                    encoding='utf-8')


def main():
    node_summary = json.loads((OUT / 'material-nodes/scene-material-nodes-summary.json')
                              .read_text(encoding='utf-8'))
    report = {'schema': 'v9_scene_texture_channels_r5.v1',
              'note': ('material channel: six scene candidates use procedural colour materials only — '
                       '0 TEX_IMAGE nodes in the bpy dump, so image-based material content analysis is '
                       'not applicable (not a pass).'),
              'scenes': {}, 'negative': []}

    for name, run in SCENES.items():
        ns = node_summary[name]
        rec = {'materialNodes': ns, 'materialChannel': 'not_applicable_no_image_textures'
               if ns['texImageNodes'] == 0 else 'analysed', 'renders': []}
        for view in VIEWS:
            p = RUNS / run / f'{view}.png'
            if not p.exists():
                rec['renders'].append({'view': view, 'exists': False})
                continue
            r = tcr.analyze_image_file(str(p))
            write(OUT / 'renders' / name / f'{view}.report.json', r)
            c = r.get('content', {})
            rec['renders'].append({'view': view, 'file': str(p.relative_to(ROOT)).replace('\\', '/'),
                                   'verdict': r['verdict'], 'classification': r['classification'],
                                   'meanLuma': c.get('luma', {}).get('mean'),
                                   'uniqueColors': c.get('uniqueColors')})
        report['scenes'][name] = rec

    # negative samples: 1x1 transparent and 1x1 black
    neg = OUT / 'negative'
    neg.mkdir(parents=True, exist_ok=True)
    (Image.new('RGBA', (1, 1), (0, 0, 0, 0))).save(neg / 'empty-transparent-1x1.png')
    (Image.new('RGB', (1, 1), (0, 0, 0))).save(neg / 'black-1x1.png')
    for fn in ('empty-transparent-1x1.png', 'black-1x1.png'):
        r = tcr.analyze_image_file(str(neg / fn))
        write(neg / (fn + '.report.json'), r)
        report['negative'].append({'file': fn, 'verdict': r['verdict'],
                                   'classification': r['classification'],
                                   'reasons': r.get('reasons', [])[:2]})
    write(OUT / 'texture-channels-scenes.json', report)
    print('SCENE_CHANNELS_OK',
          {k: [x['verdict'] for x in v['renders']] for k, v in report['scenes'].items()},
          'negative', [(x['file'], x['verdict'], x['classification']) for x in report['negative']])


if __name__ == '__main__':
    main()
