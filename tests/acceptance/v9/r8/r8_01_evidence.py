"""Copy reproducible R8-01 evidence and make candidate/evidence SHA256 manifests."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[4]
WORK = Path(r'E:\DSH-R8-20261222\topo')
EVIDENCE = ROOT / 'tests' / 'acceptance' / 'evidence' / 'v9' / 'r8' / 'r8-01'
MERGED = {
    'real': (ROOT / 'tests/acceptance/runs/v9-r7-01-real/merged/r7_01_realistic_merged.blend',
             'd531dba87079dcbfeb5f19f8d30bc17814139f19a9ae455faeabea3c7a7631cc'),
    'anime': (Path(r'E:\DSH-R7-162770c5\join\v5\merged.blend'),
              '63439802128b77ccbb70d5869bd90e3946d4c6dfffea28e481abfb80594f7ca1'),
}


def digest(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def record(path):
    return {'path': str(path), 'sha256': digest(path), 'byteLength': path.stat().st_size}


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


def report(path):
    return json.loads(path.read_text(encoding='utf-8'))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('runs', nargs='+', help='Completed asset/run directories relative to E-drive work root')
    args = parser.parse_args()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    runs = {}
    candidates = []
    parts = []
    for name in args.runs:
        run = WORK / name
        dest = EVIDENCE / name
        dest.mkdir(parents=True, exist_ok=True)
        for path in run.rglob('*'):
            if not path.is_file():
                continue
            relative = path.relative_to(run)
            if relative.parts[0] in {'visuals-first', 'visuals-current'} and (run / 'visuals').is_dir():
                continue
            suffix = path.suffix.lower()
            if suffix in {'.blend', '.npz'}:
                candidates.append(record(path))
            elif suffix in {'.json', '.png', '.log', '.svg'}:
                target = dest / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
        resources = report(run / 'resource.json')
        runs[name] = {k: v for k, v in resources.items() if k != 'samples'}
        offsets = [row['elapsedMs'] for row in resources.get('samples', [])]
        runs[name]['elapsedSamplingMeanIntervalMs'] = (offsets[-1]-offsets[0])/(len(offsets)-1) if len(offsets)>1 else None
        for path in sorted(run.glob('*.json')):
            data = report(path)
            if 'part' in data:
                status = data['status']
                if status == 'started' and resources.get('stopReason'):
                    status = 'incomplete-' + resources['stopReason']
                if status == 'unresolved' and data['asset'] == 'anime' and data['part'] == 'GLASSES' and not data.get('matchedObjects'):
                    status = 'absent-in-locked-input'
                source = data.get('source')
                if source is None and 'sourceVertices' in data:
                    source = {'vertexCount': data['sourceVertices'], 'faceCount': data['sourceFaces'],
                              'scope': 'full source skin; local crop recorded in projection'}
                parts.append({'run': name, 'report': str((dest / path.name).relative_to(EVIDENCE)),
                              'part': data['part'], 'asset': data['asset'], 'status': status,
                              'route': data.get('route'), 'source': source,
                              'result': data.get('afterProjection', data.get('result', data.get('mesh'))),
                              'projection': data.get('projection'), 'edgeFlow': data.get('edgeFlow'),
                              'quadriFlow': data.get('quadriFlow'), 'deformation': data.get('deformation'),
                              'error': data.get('error'), 'largestFaceCoverageFraction': data.get('largestFaceCoverageFraction'),
                              'candidateBlend': data.get('candidateBlend')})
    merged = {asset: dict(record(path), expectedSha256=sha, matchesExpected=digest(path) == sha)
              for asset, (path, sha) in MERGED.items()}
    by_asset = {}
    for asset in MERGED:
        measured = [p for p in parts if p['asset'] == asset and p['part'] in {
            'SKIN', 'EYE_L', 'EYE_R', 'HAIR', 'CLOTHING', 'SHOES', 'ORNAMENT', 'GLASSES'} and p['result']]
        if measured:
            totals = {key: sum(p['result'][key] for p in measured) for key in (
                'vertexCount', 'faceCount', 'quadCount', 'triangleCount', 'ngonCount', 'boundaryEdges',
                'nonManifoldEdgesOverTwoFaces', 'connectedComponentsIncludingIsolated', 'nonFourValenceVertices',
                'valence3', 'valence5', 'valenceAbove5')}
            totals['quadRatio'] = totals['quadCount']/totals['faceCount']
            by_asset[asset] = {'partCount': len(measured), 'parts': [p['part'] for p in measured],
                               'sourceV': sum(p['source']['vertexCount'] for p in measured),
                               'sourceF': sum(p['source']['faceCount'] for p in measured), 'totals': totals}
    write_json(EVIDENCE / 'summary.json', {'status': 'R8-01 not passed', 'runs': runs, 'parts': parts,
                  'perAssetMeasuredPartTotals': by_asset,
                  'mergedInputHashCheckOnly': merged,
                  'templateRoute': {
                      'candidateAcquired': True,
                      'qualifiedAsR801Pass': False,
                      'source': 'Human Base Meshes v1.4.1, Blender official release directory',
                      'bundleSha256': '811f43accbb31a88266d932f8f5563b2d13586fca0ba2693aad1f5fe582b3515',
                      'licenseMetadata': 'Body Female - Realistic collection asset_data.license=CC0; '
                                         'author=Dan Ulrich; official blender-assets repo README states CC0 - Public Domain',
                      'candidateTopology': 'GEO-body_female_realistic base cage: 10,582V/10,590F, '
                                           '10,570 quads, 1 component, 21,170 edges with 2 faces, no boundary',
                      'reason': 'Official CC0 quad body template acquired and topology-audited. '
                                'NOT yet fitted to either locked R7 asset; no projection, distance, contour, '
                                'deformation or clothing-edge-flow acceptance test performed. '
                                'It does not make R8-01 pass and does not unblock R9.'},
                  'candidateDisposition': 'Experimental only. Do not use as certified animation assets.'})
    write_json(EVIDENCE / 'candidates.sha256.json', candidates)
    table = ['# R8-01 real part topology measurements', '',
             'Experimental candidates only. Source world units are preserved; full-source inputs are locked.', '',
             '| Asset | Part | source V/F | resulting V/F | Quad % | open edges | >2-face edges | components | valence 3/4/5/>5 | status |',
             '|---|---|---:|---:|---:|---:|---:|---:|---:|---|']
    for part in parts:
        src = part['source'] or {}
        dst = part['result'] or {}
        h = dst.get('valenceHistogram', {})
        vals = '/'.join(str(h.get(str(i), 0)) for i in (3, 4, 5)) + '/' + str(dst.get('valenceAbove5', '-'))
        ratio = f'{100*dst["quadRatio"]:.2f}' if 'quadRatio' in dst else '-'
        sv, sf = src.get('vertexCount', src.get('vertices', '-')), src.get('faceCount', src.get('faces', '-'))
        table.append(f'| {part["asset"]} | {part["part"]} | {sv}/{sf} | {dst.get("vertexCount", "-")}/{dst.get("faceCount", "-")} '
                     f'| {ratio} | {dst.get("boundaryEdges", "-")} | {dst.get("nonManifoldEdgesOverTwoFaces", "-")} '
                     f'| {dst.get("connectedComponentsIncludingIsolated", "-")} | {vals} | {part["status"]} |')
    (EVIDENCE / 'table.md').write_text('\n'.join(table)+'\n', encoding='utf-8')
    manifest = []
    for path in sorted(EVIDENCE.rglob('*')):
        if path.is_file() and path.name != 'manifest.json':
            manifest.append(dict(record(path), path=str(path.relative_to(EVIDENCE))))
    for path in sorted(Path(__file__).parent.glob('r8_01_*.py')):
        manifest.append(dict(record(path), role='reproduction-script'))
    write_json(EVIDENCE / 'manifest.json', {'schema': 'r8_01_evidence.v1', 'files': manifest})
    print(f'Wrote {len(manifest)} evidence entries and {len(candidates)} candidate hashes to {EVIDENCE}')


if __name__ == '__main__':
    main()
