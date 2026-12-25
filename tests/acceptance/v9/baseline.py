"""Build a source-bound inventory from a real cafe run and local test receipts."""
import argparse
import ast
import hashlib
import json
import re
from pathlib import Path

from PIL import Image, ImageChops, ImageStat


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def inventory(run):
    manifest = read(Path('schemas/blender/manifest.v1.json'))
    kit = Path('targets/three-d/dsh_blender_kit')
    catalog = Path('skills/blender-director/catalog.json')
    skill = read(catalog)
    modules = ast.literal_eval(ast.parse((kit / '__init__.py').read_text('utf-8')).body[-1].value)
    found = {}
    for receipt in sorted(run.glob('tool-*.json'),
                          key=lambda p: int(re.search(r'tool-(\d+)\.json$', p.name).group(1))):
        data = read(receipt)
        if data['result']['ok'] is not True:
            continue
        found[data['name']] = receipt
        for op in data['args'].get('ops', []):
            found[op['opId']] = receipt
    rows = []

    def add(kind, key, version, entry, suite):
        rows.append(dict(kind=kind, name=key, version=version, entry=entry.as_posix(), sha256=sha(entry),
                         test=suite.as_posix(), test_sha256=sha(suite),
                         status='可用' if key in found else '部分',
                         latest=found[key].as_posix() if key in found else '仅离线套件，未单独真机复核'))

    acc = Path('tests/acceptance')
    for tool in manifest['tools']:
        add('tool', tool['toolName'], manifest['contractVersion'],
            Path('schemas/blender') / tool['actions'][0]['inputSchemaRef'], acc / 'blender-tools-surface.mjs')
    for op in manifest['operations']:
        add('op', op['opId'], op['opVersion'], Path('schemas/blender') / op['schemaRef'], acc / 'blender-ops-matrix.mjs')
    for mod in modules:
        suites = sorted((kit / 'tests').glob('test_*.py'))
        suite = next((s for s in suites if s.stem.startswith('test_' + mod)), None)
        if not suite:
            suite = next(s for s in suites if re.search(rf'\b{mod}\b', s.read_text('utf-8')))
        add('kit', mod, read(Path('package.json'))['version'], kit / (mod + '.py'), suite)
    for item in skill['entries']:
        add('skill', item['id'], skill['version'], catalog.parent / item['path'], acc / 'check-blender-skills.mjs')
    assert [len({r['name'] for r in rows if r['kind'] == k}) for k in ('tool','op','kit','skill')] == [13,15,14,13]
    return rows


def cases():
    source = Path('docs/internal/blender-agent/blender-agent-technical-contract-v9.md')
    report = Path('output/blender-review/README.md')
    headings = {line[3:5]: n for n, line in enumerate(report.read_text('utf-8').splitlines(), 1)
                if re.match(r'^## \d\d ', line)}
    result = ['# 01–11 事实台账', '', 'V1–V4 未知（无独立证据）。V7 未重验。用户判定来自契约 L7；观察转录自 §2，不是本轮重新盲评。',
              f'契约 `{sha(source)}`；汇报包索引 `{sha(report)}`。', '',
              '|案例|输入|用户|证据读数|观察|最早拦截|来源|','|---|---|---|---|---|---|---|']
    for n, line in enumerate(source.read_text('utf-8').splitlines(), 1):
        if not re.match(r'^\| (?:\*\*)?\d\d ', line):
            continue
        case, spec, metric, observation, _, stop = (x.strip() for x in line.strip('|').split('|'))
        key = case.strip('*')[:2]
        decision = '通过' if key == '03' else '未通过'
        links = f'[契约](../../../../../{source}#L{n}) · [报告](../../../../../{report}#L{headings[key]})'
        result.append(f'|{case}|{spec}|{decision}|{metric}|{observation}|{stop}|{links}|')
    assert len(result) == 18
    return '\n'.join(result) + '\n'


def compare(run, old):
    report = read(run / 'report.json')
    checks = report['checks']
    assert report['status'] == 'PASS' and len(checks) == 15 and all(i['status'] == 'PASS' for i in checks)
    assert checks[0]['detail']['version'] == '5.3.0'
    fresh = run / 'cafe-eevee.png'
    assert sha(fresh) == next(i['sha256'] for i in report['files'] if i['name'] == fresh.name)
    a, b = [Image.open(p).convert('RGB') for p in (old, fresh)]
    assert a.size == b.size == (1280, 960)
    return dict(run=run.as_posix(), checks=len(checks), report_sha256=sha(run/'report.json'),
                old=old.as_posix(), old_sha256=sha(old), new_sha256=sha(fresh),
                rgb_mae=ImageStat.Stat(ImageChops.difference(a, b)).mean)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('run', type=Path)
    parser.add_argument('old', type=Path)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    comparison = compare(args.run, args.old)
    rows = inventory(args.run)
    ledger = cases()
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / 'cases.md').write_text(ledger, encoding='utf-8')
    for key, data in [('capabilities', rows), ('comparison', comparison)]:
        (args.out / (key + '.json')).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    print(len(rows), comparison)
