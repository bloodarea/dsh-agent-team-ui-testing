"""Run the existing four-channel content checker against the asset-bound probe."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT/'tests/acceptance/v9/_internal_tools'))
from texture_content_report import run_channel, summarize


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('directory', type=Path)
    args = ap.parse_args()
    d = args.directory
    inputs = json.loads((d/'channel_input.json').read_text(encoding='utf-8'))
    reports = {}
    for image in inputs['images']:
        name = image['name']
        for channel, path in [('image', image['filepath']), ('memory', image['memory'])]:
            report = run_channel(channel, path, d/f'{name}-{channel}.json')
            reports[f'{name}/{channel}'] = summarize(report)
            print(name, channel, report['verdict'], flush=True)
    for channel, path in [('material', d/inputs['materialNodes']), ('glb', Path(inputs['glb']))]:
        report = run_channel(channel, path, d/f'{channel}.json')
        reports[channel] = summarize(report)
        print(channel, report['verdict'], flush=True)
    result = {'sourceSha256': inputs['sourceSha256'], 'glbScope': inputs['glbScope'],
              'glbFallbackMaterials': inputs['glbFallbackMaterials'],
              'allPassed': all(r['verdict']=='pass' for r in reports.values()),
              'reports': reports}
    (d/'four-channel-summary.json').write_text(json.dumps(result, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
