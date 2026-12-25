"""Assemble R5-02 evidence: material categories, lighting sets, near-black content checks."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
import texture_content_report as tcr  # noqa: E402

RUN = ROOT / 'tests/acceptance/runs/v9-r5-realistic-materials-v2'
OUT = ROOT / 'tests/acceptance/evidence/v9/r5-materials'


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    mmap = json.loads((RUN / 'materials-map.json').read_text(encoding='utf-8'))
    report = json.loads((RUN / 'render-report.json').read_text(encoding='utf-8'))
    rt = json.loads((RUN / 'glb-roundtrip.json').read_text(encoding='utf-8'))

    rows = mmap['materials']
    cats = {}
    for r in rows:
        if not r.get('principled'):
            continue
        c = cats.setdefault(r['category'], {'materials': [], 'roughness': [], 'metallic': [],
                                             'baseColorLinear': []})
        c['materials'].append(r['name'])
        c['roughness'].append(r['roughness'])
        c['metallic'].append(r['metallic'])
        c['baseColorLinear'].append(r['baseColorLinear'])
    wanted = ['皮肤', '针织/上衣', '牛仔', '皮革(靴)', '金属', '眼镜']
    present = [w for w in wanted if w in cats]
    missing = [w for w in wanted if w not in cats]

    # near-black content check on the 4 renders
    checks = []
    reports_dir = OUT / 'reports'
    reports_dir.mkdir(exist_ok=True)
    for mode, views in report['renders'].items():
        for view, fn in views.items():
            p = RUN / fn
            r = tcr.analyze_image_file(str(p))
            (reports_dir / f'realistic_{mode}_{view}.report.json').write_text(
                json.dumps(r, ensure_ascii=False, indent=2), encoding='utf-8')
            checks.append({'file': fn, 'mode': mode, 'view': view, 'verdict': r['verdict'],
                           'classification': r['classification'],
                           'lumaMean': r['content'].get('lumaMean'),
                           'lumaP99': r['content'].get('lumaP99')})

    out = {
        'schema': 'v9_r5_realistic_materials.v1',
        'target': 'realistic (v9-realistic-I04)',
        'source': report['source'],
        'materialSlots': report['materials'],
        'categoryCounts': report['categories'],
        'requiredCategories': {'wanted': wanted, 'present': present, 'missing': missing},
        'categoryParams': {k: {'materials': v['materials'], 'roughness': v['roughness'],
                               'metallic': v['metallic'], 'baseColorLinear': v['baseColorLinear']}
                           for k, v in cats.items()},
        'lightingSets': {
            'neutral': {'description': '3 area lights all white (1,1,1): key 420W / fill 220W / rim 300W, same positions as the studio rig',
                        'lights': ['Studio.Key', 'Studio.Fill', 'Studio.Rim']},
            'target': {'description': 'warm key (1.0,0.82,0.62) 520W from the same front-left-top key position; cool fill (0.72,0.80,1.0) 120W; rim 260W',
                       'lights': ['Studio.Key', 'Studio.Fill', 'Studio.Rim']},
        },
        'renders': report['renders'],
        'nearBlackCheck': checks,
        'roundTrip': rt,
        'addedMetal': {
            'slot': 'Metal.Buckle', 'object': 'Metal.Buckle (box on belt front)',
            'metallic': 0.9, 'roughness': 0.3,
            'baseColorLinear': [0.55, 0.57, 0.6],
            'why': '原角色无金属材质（眼镜框仅 metallic 0.2）；本轮在腰带正面加一个小金属扣以补足「金属」类别',
        },
        'limits': [
            '每类只给参数与渲染对照，没有逐材质贴图的“目标光”参考图对照，也没有外部参考图同机位像素比对。',
            '金属类不是原角色自带：本轮新加 Metal.Buckle（metallic 0.9 / roughness 0.3 / 钢灰）小金属扣补足，已在 addedMetal 记录。',
            '“无明显接缝/发黑”只做了渲染图的 texture_content_report 发黑统计，没有逐面接缝检测。',
        ],
    }
    inter = OUT / 'realistic-intersections.json'
    if inter.exists():
        ij = json.loads(inter.read_text(encoding='utf-8'))
        off = OUT / 'realistic-offset-probe.json'
        sc = OUT / 'realistic-scale-probe.json'
        entry = {
            'objectsWithOverlap': ij['objectsWithOverlap'],
            'totalOverlapPairs': sum(r['overlapPairs'] for r in ij['rows']),
            'top': ij['rows'][:8],
            'status': 'NOT FIXED',
            'note': ('胸前/袖口/裙下皮肤穿出 = 服装壳与身体结构性相交（22 个 Cloth 对象、7472 对三角形相交）；'
                     '尝试布沿法线外移 2–10mm 与身体整体缩放 0.5–3% 均未降低重叠对，如实记未修。'),
        }
        if off.exists():
            entry['clothNormalOffsetProbe'] = json.loads(off.read_text(encoding='utf-8'))
        if sc.exists():
            entry['bodyUniformShrinkProbe'] = json.loads(sc.read_text(encoding='utf-8'))
        out['bodyClothIntersection'] = entry

    (OUT / 'realistic-materials.json').write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    print('EVIDENCE_OK', out['materialSlots'], present, missing,
          [c['verdict'] for c in checks])


if __name__ == '__main__':
    main()
