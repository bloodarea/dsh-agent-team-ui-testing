"""Assemble R5-03 anime stylized evidence from the stylized run."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
import texture_content_report as tcr  # noqa: E402

RUN = ROOT / 'tests/acceptance/runs/v9-r5-anime-stylized-v1'
OUT = ROOT / 'tests/acceptance/evidence/v9/r5-materials'


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    d = json.loads((RUN / 'stylized-materials.json').read_text(encoding='utf-8'))
    after = d['after']
    before = {b['name']: b for b in d['before']}

    def cat(name):
        for key in ('Eyes', 'Hair', 'Cloth', 'Metal', 'Skin', 'Face'):
            if name.startswith(key):
                return key
        return 'other'

    groups = {}
    for name, p in after.items():
        groups.setdefault(cat(name), []).append(name)

    def signature(name):
        p = after[name]
        return (tuple(p['baseColorLinear']), tuple(map(tuple, p['toonStops'])))

    # distinctness across eye / hair / cloth / accessory
    eye_sig = {signature(n) for n in groups.get('Eyes', [])}
    hair_sig = {signature(n) for n in groups.get('Hair', [])}
    cloth_sig = {signature(n) for n in groups.get('Cloth', [])}
    acc_names = groups.get('Metal', []) + [n for n in groups.get('Cloth', [])
                                            if 'Embroider' in n or 'Waist' in n]
    acc_sig = {signature(n) for n in acc_names}
    overlap = {
        'eye_vs_hair': len(eye_sig & hair_sig), 'eye_vs_cloth': len(eye_sig & cloth_sig),
        'hair_vs_cloth': len(hair_sig & cloth_sig),
    }

    checks = []
    for name, fn in d['renders'].items():
        r = tcr.analyze_image_file(str(RUN / fn))
        (OUT / 'reports' / f'anime_stylized_{name}.report.json').write_text(
            json.dumps(r, ensure_ascii=False, indent=2), encoding='utf-8')
        checks.append({'file': fn, 'view': name, 'verdict': r['verdict'],
                       'classification': r['classification']})

    skin_before = before.get('Skin.AnimePorcelain', {})
    skin_after = after.get('Skin.AnimePorcelain', {})
    out = {
        'schema': 'v9_r5_anime_stylized.v1',
        'target': 'anime (v9-anime-I02)',
        'source': d['source'],
        'scheme': 'stylized toon: Diffuse -> ShaderToRGB -> ColorRamp(CONSTANT 3 stops) -> Emission; all 17 materials converted',
        'materialSlots': len(after),
        'principledLeft': d['principledLeft'],
        'skin': {
            'before': skin_before,
            'after': {'baseColorLinear': skin_after.get('baseColorLinear'),
                      'toonStops': skin_after.get('toonStops'),
                      'shader': skin_after.get('shader')},
            'usesPbrSkinParametersAfter': 'Principled BSDF removed; no roughness/metallic human-skin parameters',
        },
        'categoryGroups': groups,
        'distinctness': {'eye_vs_hair_overlap': overlap['eye_vs_hair'],
                         'eye_vs_cloth_overlap': overlap['eye_vs_cloth'],
                         'hair_vs_cloth_overlap': overlap['hair_vs_cloth']},
        'accessoryMaterials': acc_names,
        'renders': d['renders'],
        'nearBlackCheck': checks,
        'limits': [
            '线稿/色块与参考的逐项对照未做（未验证）：这轮只做了一套 toon ramp 材质与渲染。',
            'NPR 方案仅为 shader → emission 的 toon 色阶；没有描边/线稿 pass。',
            '没有评分记录（视觉分留待顾问/用户）。',
        ],
    }
    pal = OUT / 'anime-stylized-palette.json'
    if pal.exists():
        pj = json.loads(pal.read_text(encoding='utf-8'))
        out['paletteCompare'] = {
            'file': 'anime-stylized-palette.json',
            'meanNearestDistanceRGB': pj['meanNearestDistanceRGB'],
            'dominantHueRefDeg': pj['dominantHueRefDeg'],
            'dominantHueCandDeg': pj['dominantHueCandDeg'],
            'dominantHueDiffDeg': pj['dominantHueDiffDeg'],
            'lineArtComparison': pj['lineArtComparison'],
        }
    (OUT / 'anime-stylized.json').write_text(json.dumps(out, ensure_ascii=False, indent=2),
                                              encoding='utf-8')
    print('ANIME_EVIDENCE_OK', len(after), 'materials; casts',
          out['nearBlackCheck'][0]['verdict'], out['distinctness'])


if __name__ == '__main__':
    main()
